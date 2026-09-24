# 完整数据字典

> **状态：已被2026-09-03范围收敛决策替代。** 本文件保留为历史设计草案，包含当前不建设的CRM、合同、财务、考勤等范围，不得据此创建Model或Migration；当前范围以[`docs/domain/scope.md`](../domain/scope.md)和ADR-0003为准。

以下字段为目标物理模型。`本次建议/待确认`字段不得在评审前直接生成Migration。

## 1. 字典类型（`md_dict_type`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 字典类型 |
| 物理表名 | md_dict_type |
| 所属模块 | 主数据 |
| 业务用途 | 定义可扩展业务字典 |
| 数据来源 | ERP |
| 主数据归属 | 主数据 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `code` | 字典类型编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | employee_status | 字典类型编码 |
| 3 | `name` | 字典类型名称 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | 员工状态 | 字典类型名称 |
| 4 | `is_system` | 是否系统字典 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | true | 是否系统字典 |
| 5 | `is_extensible` | 是否允许扩展 | boolean | - | 是 | true | 否 | - | 否 | 否 | 否 | ERP | false | 是否允许扩展 |
| 6 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | ACTIVE | 状态 |
| 7 | `description` | 说明 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | 员工生命周期状态 | 说明 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 2. 字典项（`md_dict_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 字典项 |
| 物理表名 | md_dict_item |
| 所属模块 | 主数据 |
| 业务用途 | 保存字典值、中文名称和排序 |
| 数据来源 | ERP |
| 主数据归属 | 主数据 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `dict_type_id` | 字典类型主键 | bigint | - | 是 | - | 否 | md_dict_type.id | UK1 | 是 | 否 | ERP | - | 字典类型主键 |
| 3 | `value` | 存储值 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | ACTIVE | 存储值 |
| 4 | `label` | 中文含义 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | 在职 | 中文含义 |
| 5 | `sort_order` | 排序号 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | 10 | 排序号 |
| 6 | `is_default` | 是否默认 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | true | 是否默认 |
| 7 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | ACTIVE | 状态 |
| 8 | `effective_from` | 生效时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 生效时间 |
| 9 | `effective_to` | 失效时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效时间 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 3. 系统配置（`sys_config`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 系统配置 |
| 物理表名 | sys_config |
| 所属模块 | 主数据 |
| 业务用途 | 保存可审计的非密钥业务配置；密钥仅放环境变量/密钥服务 |
| 数据来源 | ERP |
| 主数据归属 | 主数据 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `config_key` | 配置键 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | payroll.lock_day | 配置键 |
| 3 | `config_value` | 配置值密文或普通值 | text | - | 是 | - | 否 | - | 否 | 否 | 按项 | ERP | 5 | 配置值密文或普通值 |
| 4 | `value_type` | 值类型 | varchar | 20 | 是 | STRING | 否 | - | 否 | 否 | 否 | ERP | INTEGER | 值类型 |
| 5 | `is_secret` | 是否敏感 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | false | 是否敏感 |
| 6 | `scope_type` | 作用域类型 | varchar | 20 | 是 | GLOBAL | 否 | - | 否 | 是 | 否 | ERP | COMPANY | 作用域类型 |
| 7 | `scope_id` | 作用域对象主键 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 多态作用域，不建物理外键 |
| 8 | `description` | 说明 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 说明 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 4. 法人主体（`organization_legal_entity`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 法人主体 |
| 物理表名 | organization_legal_entity |
| 所属模块 | 组织 |
| 业务用途 | 公司/法人主体主数据 |
| 数据来源 | ERP |
| 主数据归属 | 组织 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `code` | 公司编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | COMPANY-001 | 公司编码 |
| 3 | `name` | 公司名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | 示例科技有限公司 | 公司名称 |
| 4 | `credit_code` | 统一社会信用代码 | varchar | 64 | 否 | - | 否 | - | UK2 | 否 | L3 | ERP | 9111... | 统一社会信用代码 |
| 5 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | ACTIVE | 状态 |
| 6 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 7 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 8 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 9 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 10 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 11 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 5. 部门（`organization_department`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 部门 |
| 物理表名 | organization_department |
| 所属模块 | 组织 |
| 业务用途 | 组织树及生效区间 |
| 数据来源 | ERP |
| 主数据归属 | 组织 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `code` | 部门编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | D-PMO | 部门编码 |
| 4 | `name` | 部门名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | 项目管理部 | 部门名称 |
| 5 | `parent_id` | 上级部门主键 | uuid | - | 否 | - | 否 | organization_department.id | 否 | 是 | 否 | ERP | - | 上级部门主键 |
| 6 | `valid_from` | 生效日期 | date | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | 2026-01-01 | 生效日期 |
| 7 | `valid_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 8 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 6. 岗位（`organization_position`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 岗位 |
| 物理表名 | organization_position |
| 所属模块 | 组织 |
| 业务用途 | 岗位、职族和职级目录 |
| 数据来源 | ERP |
| 主数据归属 | 组织 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `code` | 岗位编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | POS-PM | 岗位编码 |
| 4 | `name` | 岗位名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | 项目经理 | 岗位名称 |
| 5 | `job_family` | 职族 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 职族 |
| 6 | `job_level` | 职级 | varchar | 50 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 职级 |
| 7 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 7. 办公地点（`organization_work_site`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 办公地点 |
| 物理表名 | organization_work_site |
| 所属模块 | 组织 |
| 业务用途 | 员工办公地点目录 |
| 数据来源 | ERP |
| 主数据归属 | 组织 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `code` | 地点编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | SITE-BJ | 地点编码 |
| 4 | `name` | 地点名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | 北京办公室 | 地点名称 |
| 5 | `city` | 城市 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 城市 |
| 6 | `address` | 详细地址 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | L2 | ERP | - | 详细地址 |
| 7 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 8. ERP登录主体（`iam_user`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | ERP登录主体 |
| 物理表名 | iam_user |
| 所属模块 | 身份权限 |
| 业务用途 | Django认证主体；仅为获准访问ERP的人创建，不等于全体员工 |
| 数据来源 | Django AbstractUser |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 停用后10年 |
| 敏感等级 | L3敏感 |
| 现状 | 代码已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `username` | 内部用户名 | varchar | 150 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | fs_xxx | 可由飞书身份派生；不作为员工编号 |
| 3 | `password` | 密码摘要 | varchar | 128 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | !unusable | 纯飞书SSO账号应设置不可用密码 |
| 4 | `first_name` | 名 | varchar | 150 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 名 |
| 5 | `last_name` | 姓 | varchar | 150 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 姓 |
| 6 | `email` | 登录邮箱快照 | varchar | 254 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 登录邮箱快照 |
| 7 | `is_active` | 是否启用 | boolean | - | 是 | true | 否 | - | 否 | 是 | 否 | ERP | - | 是否启用 |
| 8 | `is_staff` | 是否后台人员 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否后台人员 |
| 9 | `is_superuser` | 是否超级管理员 | boolean | - | 是 | false | 否 | - | 否 | 否 | L3 | ERP | - | 是否超级管理员 |
| 10 | `last_login` | 最近登录时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 最近登录时间 |
| 11 | `date_joined` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 否 | 否 | ERP | - | 创建时间 |

## 9. 飞书身份绑定（`iam_feishu_identity`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 飞书身份绑定 |
| 物理表名 | iam_feishu_identity |
| 所属模块 | 身份权限 |
| 业务用途 | 分离保存飞书租户、开放身份与本地登录/员工映射 |
| 数据来源 | 飞书通讯录/SSO |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 解绑后10年 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `tenant_id` | 飞书租户主键 | bigint | - | 是 | - | 否 | integration_feishu_tenant.id | 否 | 是 | 否 | 飞书 | - | 飞书租户主键 |
| 3 | `user_id` | ERP登录主体主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 没有ERP访问权的员工可以为空 |
| 4 | `employment_id` | 任职关系主键 | uuid | - | 否 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 未匹配/外部协作者允许为空 |
| 5 | `app_id` | 飞书应用标识 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 飞书应用标识 |
| 6 | `tenant_key` | 飞书租户标识 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 飞书租户标识 |
| 7 | `open_id` | 用户开放标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 用户开放标识 |
| 8 | `union_id` | 用户统一标识 | varchar | 128 | 否 | - | 否 | - | 否 | 是 | 否 | 飞书 | - | 用户统一标识 |
| 9 | `feishu_user_id` | 租户内用户标识 | varchar | 128 | 否 | - | 否 | - | 否 | 是 | 否 | 飞书 | - | 租户内用户标识 |
| 10 | `employee_no_snapshot` | 员工编号快照 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | 飞书工作信息 | - | 只用于匹配/审计，权威值在hr_employment |
| 11 | `bound_at` | 绑定时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 绑定时间 |
| 12 | `unbound_at` | 解绑时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 解绑时间 |
| 13 | `status` | 绑定状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 绑定状态 |
| 14 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 15 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 16 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 17 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 18 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 19 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 10. Django角色组（`auth_group`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | Django角色组 |
| 物理表名 | auth_group |
| 所属模块 | 身份权限 |
| 业务用途 | 复用Django Group作为角色主表，避免建设重复RBAC |
| 数据来源 | Django auth |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码依赖已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `name` | 角色组名称 | varchar | 150 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | 项目经理 | 角色组名称 |

## 11. Django权限（`auth_permission`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | Django权限 |
| 物理表名 | auth_permission |
| 所属模块 | 身份权限 |
| 业务用途 | 复用Django Permission作为权限主表 |
| 数据来源 | Django auth |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码依赖已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `name` | 权限名称 | varchar | 255 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 权限名称 |
| 3 | `content_type_id` | 内容类型主键 | bigint | - | 是 | - | 否 | django_content_type.id | UK1 | 是 | 否 | Django auth | - | 内容类型主键 |
| 4 | `codename` | 权限代号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | export_payslip | 权限代号 |

## 12. 角色权限（`auth_group_permissions`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 角色权限 |
| 物理表名 | auth_group_permissions |
| 所属模块 | 身份权限 |
| 业务用途 | Django角色组与权限多对多 |
| 数据来源 | Django auth |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码依赖已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `group_id` | 角色组主键 | bigint | - | 是 | - | 否 | auth_group.id | UK1 | 是 | 否 | ERP | - | 角色组主键 |
| 3 | `permission_id` | 权限主键 | bigint | - | 是 | - | 否 | auth_permission.id | UK1 | 是 | 否 | ERP | - | 权限主键 |

## 13. 角色扩展（`iam_role_profile`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 角色扩展 |
| 物理表名 | iam_role_profile |
| 所属模块 | 身份权限 |
| 业务用途 | 为Django Group补充稳定编码、角色类型与状态 |
| 数据来源 | ERP |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `group_id` | Django角色组主键 | bigint | - | 是 | - | 否 | auth_group.id | UK1 | 是 | 否 | ERP | - | Django角色组主键 |
| 3 | `code` | 角色编码 | varchar | 64 | 是 | - | 否 | - | UK2 | 是 | 否 | ERP | PROJECT_MANAGER | 角色编码 |
| 4 | `role_type` | 角色类型 | varchar | 20 | 是 | BUSINESS | 否 | - | 否 | 是 | 否 | ERP | - | 角色类型 |
| 5 | `is_system` | 是否系统角色 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否系统角色 |
| 6 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 7 | `description` | 说明 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 说明 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 14. 权限策略扩展（`iam_permission_policy`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 权限策略扩展 |
| 物理表名 | iam_permission_policy |
| 所属模块 | 身份权限 |
| 业务用途 | 为Django Permission补充菜单、按钮、API、导出和风险元数据 |
| 数据来源 | ERP |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `permission_id` | Django权限主键 | bigint | - | 是 | - | 否 | auth_permission.id | UK1 | 是 | 否 | ERP | - | Django权限主键 |
| 3 | `code` | 权限编码 | varchar | 128 | 是 | - | 否 | - | UK2 | 是 | 否 | ERP | payroll.payslip.export | 权限编码 |
| 4 | `resource_type` | 资源类型 | varchar | 20 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | API | 资源类型 |
| 5 | `http_method` | HTTP方法 | varchar | 10 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | POST | HTTP方法 |
| 6 | `route_pattern` | 路由模式 | varchar | 255 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 路由模式 |
| 7 | `risk_level` | 风险等级 | varchar | 20 | 是 | NORMAL | 否 | - | 否 | 是 | 否 | ERP | - | 风险等级 |
| 8 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 15. 用户角色成员关系（`iam_user_groups`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 用户角色成员关系 |
| 物理表名 | iam_user_groups |
| 所属模块 | 身份权限 |
| 业务用途 | Django用户与角色组多对多，是角色成员关系唯一来源 |
| 数据来源 | Django auth |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_id` | ERP登录主体主键 | bigint | - | 是 | - | 否 | iam_user.id | UK1 | 是 | 否 | ERP | - | ERP登录主体主键 |
| 3 | `group_id` | Django角色组主键 | bigint | - | 是 | - | 否 | auth_group.id | UK1 | 是 | 否 | ERP | - | Django角色组主键 |

## 16. 用户角色公司范围（`iam_user_group_scope`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 用户角色公司范围 |
| 物理表名 | iam_user_group_scope |
| 所属模块 | 身份权限 |
| 业务用途 | 为用户角色成员关系限定公司与有效期 |
| 数据来源 | ERP |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_group_id` | 用户角色关系主键 | bigint | - | 是 | - | 否 | iam_user_groups.id | UK1 | 是 | 否 | ERP | - | 用户角色关系主键 |
| 3 | `company_id` | 公司主键 | uuid | - | 否 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 为空表示全局角色，仅平台角色允许 |
| 4 | `valid_from` | 生效时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 否 | 否 | ERP | - | 生效时间 |
| 5 | `valid_to` | 失效时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效时间 |
| 6 | `granted_by` | 授权人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 授权人主键 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 17. 角色数据范围（`iam_data_scope`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 角色数据范围 |
| 物理表名 | iam_data_scope |
| 所属模块 | 身份权限 |
| 业务用途 | 为Django角色组定义公司/部门/本人/自定义/项目成员范围 |
| 数据来源 | ERP |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `group_id` | 角色组主键 | bigint | - | 是 | - | 否 | auth_group.id | UK1 | 是 | 否 | ERP | - | 角色组主键 |
| 3 | `resource_code` | 业务资源编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | project | 业务资源编码 |
| 4 | `scope_type` | 范围类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | DEPARTMENT_AND_CHILDREN | 范围类型 |
| 5 | `include_children` | 是否含下级部门 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否含下级部门 |
| 6 | `allow_export` | 是否允许导出 | boolean | - | 是 | false | 否 | - | 否 | 否 | L3 | ERP | - | 是否允许导出 |
| 7 | `field_mask_policy` | 字段脱敏策略 | varchar | 64 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | PAYROLL_MASKED | 字段脱敏策略 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 18. 自定义数据范围目标（`iam_data_scope_target`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 自定义数据范围目标 |
| 物理表名 | iam_data_scope_target |
| 所属模块 | 身份权限 |
| 业务用途 | 保存自定义数据范围的公司/部门目标 |
| 数据来源 | ERP |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `data_scope_id` | 数据范围主键 | bigint | - | 是 | - | 否 | iam_data_scope.id | UK1 | 是 | 否 | ERP | - | 数据范围主键 |
| 3 | `target_type` | 目标类型 | varchar | 20 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | DEPARTMENT | 目标类型 |
| 4 | `target_id` | 目标对象主键 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 跨UUID/BIGINT多态标识，不建物理外键，服务层校验 |
| 5 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 6 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 7 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 8 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 9 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 10 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 19. 人员（`hr_person`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员 |
| 物理表名 | hr_person |
| 所属模块 | 人事 |
| 业务用途 | 自然人主档，与任职和登录主体分离 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `legal_name` | 法定姓名 | varchar | 100 | 是 | - | 否 | - | 否 | 是 | L3 | ERP | 张三 | 法定姓名 |
| 3 | `gender` | 性别 | varchar | 20 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 性别 |
| 4 | `ethnicity` | 民族 | varchar | 50 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 民族 |
| 5 | `native_place` | 籍贯 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 籍贯 |
| 6 | `political_status` | 政治面貌 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 政治面貌 |
| 7 | `person_status` | 人员状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | ACTIVE | 人员状态 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 20. 人员隐私信息（`hr_person_private`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员隐私信息 |
| 物理表名 | hr_person_private |
| 所属模块 | 人事 |
| 业务用途 | 身份证件、联系方式等隔离加密信息 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | UK1 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `id_type` | 证件类型 | varchar | 30 | 是 | CN_ID | 否 | - | 否 | 否 | 否 | ERP | - | 证件类型 |
| 4 | `id_number_encrypted` | 证件号码密文 | bytea | - | 是 | - | 否 | - | 否 | 否 | L4严格 | 专人维护 | - | 证件号码密文 |
| 5 | `id_number_hash` | 证件号码检索摘要 | char | 64 | 是 | - | 否 | - | UK2 | 是 | L4严格 | 系统计算 | - | 证件号码检索摘要 |
| 6 | `birth_date` | 出生日期 | date | - | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 出生日期 |
| 7 | `mobile_encrypted` | 手机号密文 | bytea | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 手机号密文 |
| 8 | `mobile_hash` | 手机号检索摘要 | char | 64 | 否 | - | 否 | - | 否 | 是 | L4严格 | 系统计算 | - | 手机号检索摘要 |
| 9 | `email_encrypted` | 邮箱密文 | bytea | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 邮箱密文 |
| 10 | `email_hash` | 邮箱检索摘要 | char | 64 | 否 | - | 否 | - | 否 | 是 | L4严格 | 系统计算 | - | 邮箱检索摘要 |
| 11 | `contact_address_encrypted` | 联系地址密文 | bytea | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 联系地址密文 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 21. 紧急联系人（`hr_emergency_contact`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 紧急联系人 |
| 物理表名 | hr_emergency_contact |
| 所属模块 | 人事 |
| 业务用途 | 人员紧急联系人 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `name` | 联系人姓名 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 联系人姓名 |
| 4 | `relationship` | 与本人关系 | varchar | 50 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 与本人关系 |
| 5 | `mobile_encrypted` | 手机号密文 | bytea | - | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 手机号密文 |
| 6 | `mobile_hash` | 手机号检索摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | L4严格 | 系统计算 | - | 手机号检索摘要 |
| 7 | `is_primary` | 是否主要联系人 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否主要联系人 |
| 8 | `valid_from` | 生效日期 | date | - | 是 | current_date | 否 | - | 否 | 否 | 否 | ERP | - | 生效日期 |
| 9 | `valid_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 22. 任职关系（`hr_employment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 任职关系 |
| 物理表名 | hr_employment |
| 所属模块 | 人事 |
| 业务用途 | 人员在某法人主体下的稳定雇佣关系与员工编号 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 4 | `employee_no` | 员工编号 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | 人员主库专人维护 | E20260001 | 公司范围内唯一、不可复用；实习转全职保持不变 |
| 5 | `employment_type` | 任职类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | INTERN | 任职类型 |
| 6 | `employment_status` | 任职状态 | varchar | 30 | 是 | PENDING_ONBOARD | 否 | - | 否 | 是 | 否 | ERP | - | 任职状态 |
| 7 | `hire_date` | 入职日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 入职日期 |
| 8 | `first_work_date` | 首次参加工作日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 首次参加工作日期 |
| 9 | `termination_date` | 离职日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 离职日期 |
| 10 | `work_mode` | 办公模式 | varchar | 20 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 办公模式 |
| 11 | `work_site_id` | 办公地点主键 | uuid | - | 否 | - | 否 | organization_work_site.id | 否 | 是 | 否 | ERP | - | 办公地点主键 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 23. 组织任职履历（`hr_assignment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 组织任职履历 |
| 物理表名 | hr_assignment |
| 所属模块 | 人事 |
| 业务用途 | 部门、岗位、直属经理的有效期履历 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `department_id` | 部门主键 | uuid | - | 是 | - | 否 | organization_department.id | 否 | 是 | 否 | ERP | - | 部门主键 |
| 4 | `position_id` | 岗位主键 | uuid | - | 否 | - | 否 | organization_position.id | 否 | 是 | 否 | ERP | - | 岗位主键 |
| 5 | `manager_employment_id` | 直属经理任职主键 | uuid | - | 否 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 直属经理任职主键 |
| 6 | `is_primary` | 是否主任职 | boolean | - | 是 | true | 否 | - | 否 | 是 | 否 | ERP | - | 是否主任职 |
| 7 | `effective_from` | 生效日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 生效日期 |
| 8 | `effective_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 失效日期 |
| 9 | `change_reason` | 变更原因 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更原因 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 24. 任职类型历史（`hr_employment_type_history`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 任职类型历史 |
| 物理表名 | hr_employment_type_history |
| 所属模块 | 人事 |
| 业务用途 | 保存实习、全职、外包等类型变化 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `employment_type` | 任职类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 任职类型 |
| 4 | `effective_from` | 生效日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 生效日期 |
| 5 | `effective_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 6 | `change_reason` | 变更原因 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更原因 |
| 7 | `lifecycle_case_id` | 生命周期单据主键 | uuid | - | 否 | - | 否 | hr_lifecycle_case.id | 否 | 是 | 否 | ERP | - | 生命周期单据主键 |
| 8 | `created_by` | 变更人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 原图UUID按已落地iam_user BIGINT修正 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |

## 25. 劳动合同（`hr_employment_contract`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 劳动合同 |
| 物理表名 | hr_employment_contract |
| 所属模块 | 人事 |
| 业务用途 | 员工劳动/实习/劳务合同及续签 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 终止后10年 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `legal_entity_id` | 合同主体主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | 否 | 是 | 否 | ERP | - | 合同主体主键 |
| 4 | `contract_no` | 合同编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 合同编号 |
| 5 | `contract_type` | 合同类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 合同类型 |
| 6 | `signing_form` | 签署形式 | varchar | 20 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 签署形式 |
| 7 | `start_date` | 开始日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 开始日期 |
| 8 | `end_date` | 结束日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 结束日期 |
| 9 | `status` | 合同状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 合同状态 |
| 10 | `renewal_no` | 续签序号 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 续签序号 |
| 11 | `document_id` | 人员附件主键 | uuid | - | 否 | - | 否 | hr_document.id | 否 | 是 | 否 | ERP | - | 人员附件主键 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 26. 试用转正（`hr_probation`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 试用转正 |
| 物理表名 | hr_probation |
| 所属模块 | 人事 |
| 业务用途 | 试用期与转正结果 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `start_date` | 试用开始日期 | date | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 试用开始日期 |
| 4 | `expected_regularization_date` | 预计转正日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 预计转正日期 |
| 5 | `actual_regularization_date` | 实际转正日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 实际转正日期 |
| 6 | `status` | 转正状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 转正状态 |
| 7 | `lifecycle_case_id` | 生命周期单据主键 | uuid | - | 否 | - | 否 | hr_lifecycle_case.id | 否 | 是 | 否 | ERP | - | 生命周期单据主键 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 27. 教育经历（`hr_education`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 教育经历 |
| 物理表名 | hr_education |
| 所属模块 | 人事 |
| 业务用途 | 人员教育背景 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `school_name` | 学校名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 学校名称 |
| 4 | `education_level` | 学历层次 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 学历层次 |
| 5 | `school_tier` | 院校层次 | varchar | 50 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 院校层次 |
| 6 | `major_name` | 专业名称 | varchar | 200 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 专业名称 |
| 7 | `major_category` | 专业分类 | varchar | 100 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 专业分类 |
| 8 | `graduation_month` | 毕业年月 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 毕业年月 |
| 9 | `language_level` | 外语等级 | varchar | 50 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 外语等级 |
| 10 | `is_highest` | 是否最高学历 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | ERP | - | 是否最高学历 |
| 11 | `document_id` | 学历附件主键 | uuid | - | 否 | - | 否 | hr_document.id | 否 | 是 | 否 | ERP | - | 学历附件主键 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 28. 能力目录（`hr_skill_catalog`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 能力目录 |
| 物理表名 | hr_skill_catalog |
| 所属模块 | 人事 |
| 业务用途 | 技能与能力标准目录 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `code` | 能力编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 能力编码 |
| 3 | `name` | 能力名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 能力名称 |
| 4 | `category` | 能力分类 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 能力分类 |
| 5 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 6 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 7 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 8 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 9 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 10 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 11 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 29. 人员能力（`hr_person_skill`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员能力 |
| 物理表名 | hr_person_skill |
| 所属模块 | 人事 |
| 业务用途 | 人员与技能多对多及熟练度 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | UK1 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `skill_id` | 能力主键 | uuid | - | 是 | - | 否 | hr_skill_catalog.id | UK1 | 是 | 否 | ERP | - | 能力主键 |
| 4 | `proficiency` | 熟练程度 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 熟练程度 |
| 5 | `source` | 信息来源 | varchar | 30 | 是 | MANUAL | 否 | - | 否 | 否 | 否 | ERP | - | 信息来源 |
| 6 | `verified_at` | 核验时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 核验时间 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 30. 培养记录（`hr_development_enrollment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 培养记录 |
| 物理表名 | hr_development_enrollment |
| 所属模块 | 人事 |
| 业务用途 | 培养计划参加和完成结果 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `development_plan` | 培养计划 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 培养计划 |
| 4 | `training_start_date` | 培养开始日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 培养开始日期 |
| 5 | `training_status` | 培养状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 培养状态 |
| 6 | `completion_date` | 完成日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 完成日期 |
| 7 | `completion_result` | 完成结果 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 完成结果 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 31. 福利参保（`hr_benefit_enrollment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 福利参保 |
| 物理表名 | hr_benefit_enrollment |
| 所属模块 | 人事 |
| 业务用途 | 社保、公积金等参保有效期 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `benefit_type` | 福利类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 福利类型 |
| 4 | `legal_entity_id` | 参保主体主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | 否 | 是 | 否 | ERP | - | 参保主体主键 |
| 5 | `status` | 参保状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 参保状态 |
| 6 | `start_date` | 开始日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 开始日期 |
| 7 | `end_date` | 结束日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 结束日期 |
| 8 | `effective_from` | 生效日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 生效日期 |
| 9 | `effective_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 32. 工资卡账户（`payroll_bank_account`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 工资卡账户 |
| 物理表名 | payroll_bank_account |
| 所属模块 | 薪资 |
| 业务用途 | 工资发放银行卡的加密信息 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 失效后10年 |
| 敏感等级 | L4严格 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 是 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `bank_code` | 银行编码 | varchar | 32 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 银行编码 |
| 4 | `account_number_encrypted` | 账户号码密文 | bytea | - | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 账户号码密文 |
| 5 | `account_number_hash` | 账户号码摘要 | char | 64 | 是 | - | 否 | - | UK1 | 是 | L4严格 | 系统计算 | - | 账户号码摘要 |
| 6 | `account_number_masked` | 账户号码掩码 | varchar | 32 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | ****1234 | 账户号码掩码 |
| 7 | `branch_name` | 开户行 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 开户行 |
| 8 | `is_primary` | 是否主账户 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | ERP | - | 是否主账户 |
| 9 | `valid_from` | 生效日期 | date | - | 是 | current_date | 否 | - | 否 | 否 | 否 | ERP | - | 生效日期 |
| 10 | `valid_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 11 | `document_id` | 银行卡附件主键 | uuid | - | 否 | - | 否 | hr_document.id | 否 | 是 | 否 | ERP | - | 银行卡附件主键 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 33. 人员附件（`hr_document`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员附件 |
| 物理表名 | hr_document |
| 所属模块 | 人事 |
| 业务用途 | 人员域附件关系；TOS对象元数据统一由file_object持有 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 按附件类型，至少10年 |
| 敏感等级 | L4严格 |
| 现状 | 原设计已存在（目标归一化） |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `person_id` | 人员主键 | uuid | - | 否 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 否 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `document_type` | 附件类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 附件类型 |
| 5 | `file_object_id` | 文件对象主键 | bigint | - | 是 | - | 否 | file_object.id | UK1 | 是 | 否 | 本次归一化建议 | - | 替代原设计中重复的bucket/object_key等字段，迁移前需评审 |
| 6 | `document_no` | 证照/文件编号 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | L3 | ERP | - | 证照/文件编号 |
| 7 | `valid_from` | 生效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 生效日期 |
| 8 | `valid_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 失效日期 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 34. 招聘来源（`hr_recruitment_origin`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 招聘来源 |
| 物理表名 | hr_recruitment_origin |
| 所属模块 | 人事 |
| 业务用途 | 任职关系的招聘与入职来源追溯 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `candidate_ref` | 候选人来源引用 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 候选人来源引用 |
| 4 | `recruiter_contact` | 招聘联系人 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 招聘联系人 |
| 5 | `recruitment_entry_no` | 招聘登记编号 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 招聘登记编号 |
| 6 | `recruitment_plan_ref` | 招聘计划引用 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 招聘计划引用 |
| 7 | `onboarding_checklist_ref` | 入职清单引用 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 入职清单引用 |
| 8 | `resume_source` | 简历来源 | varchar | 100 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 简历来源 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 35. 人员生命周期单据（`hr_lifecycle_case`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员生命周期单据 |
| 物理表名 | hr_lifecycle_case |
| 所属模块 | 人事 |
| 业务用途 | 入职、转正、调岗、转类型、离职等人事变更权威单据 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `case_type` | 单据类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | TERMINATION | 单据类型 |
| 4 | `source` | 来源 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | FEISHU_APPROVAL | 来源 |
| 5 | `source_instance_code` | 来源实例编号 | varchar | 128 | 否 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 来源实例编号 |
| 6 | `status` | 单据状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 单据状态 |
| 7 | `effective_date` | 业务生效日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务生效日期 |
| 8 | `requested_at` | 申请时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 申请时间 |
| 9 | `approved_at` | 批准时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 批准时间 |
| 10 | `executed_at` | 执行时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 执行时间 |
| 11 | `failure_reason` | 失败原因 | text | - | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 失败原因 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 36. 人员生命周期事件（`hr_lifecycle_event`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 人员生命周期事件 |
| 物理表名 | hr_lifecycle_event |
| 所属模块 | 人事 |
| 业务用途 | 不可变记录人员状态变化及外部事件来源 |
| 数据来源 | ERP |
| 主数据归属 | 人事 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `case_id` | 生命周期单据主键 | uuid | - | 是 | - | 否 | hr_lifecycle_case.id | 否 | 是 | 否 | ERP | - | 生命周期单据主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `event_type` | 事件类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 事件类型 |
| 5 | `from_status` | 变更前状态 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更前状态 |
| 6 | `to_status` | 变更后状态 | varchar | 30 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更后状态 |
| 7 | `source_event_id` | 外部事件业务编号 | varchar | 128 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 外部事件业务编号 |
| 8 | `source_inbox_event_id` | 集成收件箱主键 | uuid | - | 否 | - | 否 | integration_inbox_event.id | 否 | 是 | 否 | 本次建议/待确认 | - | 建议用于端到端追溯；尚未批准，不是原模型事实 |
| 9 | `occurred_at` | 发生时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发生时间 |
| 10 | `operator_type` | 操作人类型 | varchar | 30 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 操作人类型 |
| 11 | `payload_hash` | 载荷摘要 | char | 64 | 是 | - | 否 | - | 否 | 否 | 否 | 系统计算 | - | 载荷摘要 |

## 37. 客户（`crm_customer`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 客户 |
| 物理表名 | crm_customer |
| 所属模块 | 客户商机 |
| 业务用途 | 客户主体与归属关系 |
| 数据来源 | ERP |
| 主数据归属 | 客户商机 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 归属公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 归属公司主键 |
| 3 | `customer_code` | 客户编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | C20260001 | 客户编码 |
| 4 | `name` | 客户名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 客户名称 |
| 5 | `short_name` | 客户简称 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 客户简称 |
| 6 | `credit_code` | 统一社会信用代码 | varchar | 64 | 否 | - | 否 | - | UK2 | 是 | L3 | ERP | - | 统一社会信用代码 |
| 7 | `customer_type` | 客户类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 客户类型 |
| 8 | `industry_code` | 行业编码 | varchar | 50 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 行业编码 |
| 9 | `owner_user_id` | 客户负责人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 客户负责人主键 |
| 10 | `status` | 客户状态 | varchar | 30 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 客户状态 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 38. 客户联系人（`crm_customer_contact`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 客户联系人 |
| 物理表名 | crm_customer_contact |
| 所属模块 | 客户商机 |
| 业务用途 | 客户联系人及沟通方式 |
| 数据来源 | ERP |
| 主数据归属 | 客户商机 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `customer_id` | 客户主键 | bigint | - | 是 | - | 否 | crm_customer.id | 否 | 是 | 否 | ERP | - | 客户主键 |
| 3 | `name` | 联系人姓名 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 联系人姓名 |
| 4 | `title` | 职务 | varchar | 100 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 职务 |
| 5 | `mobile_encrypted` | 手机号密文 | bytea | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 手机号密文 |
| 6 | `mobile_hash` | 手机号摘要 | char | 64 | 否 | - | 否 | - | 否 | 是 | L4严格 | 系统计算 | - | 手机号摘要 |
| 7 | `email_encrypted` | 邮箱密文 | bytea | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 邮箱密文 |
| 8 | `email_hash` | 邮箱摘要 | char | 64 | 否 | - | 否 | - | 否 | 是 | L4严格 | 系统计算 | - | 邮箱摘要 |
| 9 | `is_primary` | 是否主要联系人 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | ERP | - | 是否主要联系人 |
| 10 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 否 | 否 | ERP | - | 状态 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 39. 商机（`crm_opportunity`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 商机 |
| 物理表名 | crm_opportunity |
| 所属模块 | 客户商机 |
| 业务用途 | 销售机会、阶段、预计金额和赢单归因 |
| 数据来源 | ERP |
| 主数据归属 | 客户商机 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 归属公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 归属公司主键 |
| 3 | `opportunity_no` | 商机编号 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 商机编号 |
| 4 | `customer_id` | 客户主键 | bigint | - | 是 | - | 否 | crm_customer.id | 否 | 是 | 否 | ERP | - | 客户主键 |
| 5 | `name` | 商机名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 商机名称 |
| 6 | `stage` | 商机阶段 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 商机阶段 |
| 7 | `expected_amount` | 预计金额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 预计金额 |
| 8 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 9 | `probability` | 赢单概率 | numeric | 5,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 赢单概率 |
| 10 | `expected_close_date` | 预计关闭日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 预计关闭日期 |
| 11 | `owner_user_id` | 商机负责人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 商机负责人主键 |
| 12 | `status` | 状态 | varchar | 30 | 是 | OPEN | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 13 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 14 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 15 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 16 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 17 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 18 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 40. 商机阶段历史（`crm_opportunity_stage_history`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 商机阶段历史 |
| 物理表名 | crm_opportunity_stage_history |
| 所属模块 | 客户商机 |
| 业务用途 | 不可变保存商机阶段和金额变化 |
| 数据来源 | ERP |
| 主数据归属 | 客户商机 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `opportunity_id` | 商机主键 | bigint | - | 是 | - | 否 | crm_opportunity.id | 否 | 是 | 否 | ERP | - | 商机主键 |
| 3 | `from_stage` | 原阶段 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 原阶段 |
| 4 | `to_stage` | 新阶段 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 新阶段 |
| 5 | `amount_snapshot` | 金额快照 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 金额快照 |
| 6 | `changed_by` | 变更人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 变更人主键 |
| 7 | `changed_at` | 变更时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 变更时间 |
| 8 | `reason` | 变更原因 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更原因 |

## 41. 项目（`project_project`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目 |
| 物理表名 | project_project |
| 所属模块 | 项目 |
| 业务用途 | 项目全生命周期、阶段门与经营状态权威主表 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 归属公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 归属公司主键 |
| 3 | `project_code` | 项目编号 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | P20260001 | 清洗后的同步业务键；飞书record_id不得替代 |
| 4 | `name` | 项目名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 项目名称 |
| 5 | `customer_id` | 客户主键 | bigint | - | 是 | - | 否 | crm_customer.id | 否 | 是 | 否 | ERP | - | 客户主键 |
| 6 | `opportunity_id` | 来源商机主键 | bigint | - | 否 | - | 否 | crm_opportunity.id | 否 | 是 | 否 | ERP | - | 来源商机主键 |
| 7 | `project_manager_user_id` | 项目经理登录主体主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 项目经理登录主体主键 |
| 8 | `status` | 项目状态 | varchar | 30 | 是 | APPLYING | 否 | - | 否 | 是 | 否 | ERP | - | 项目状态 |
| 9 | `current_gate` | 当前阶段门 | varchar | 10 | 是 | G1 | 否 | - | 否 | 是 | 否 | ERP | - | 当前阶段门 |
| 10 | `planned_start_date` | 计划开始日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计划开始日期 |
| 11 | `planned_end_date` | 计划结束日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计划结束日期 |
| 12 | `actual_start_date` | 实际开始日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 实际开始日期 |
| 13 | `actual_end_date` | 实际结束日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 实际结束日期 |
| 14 | `budget_amount` | 预算金额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 预算金额 |
| 15 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 16 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 17 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 18 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 19 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 20 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 21 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 42. 项目阶段门（`project_stage_gate`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目阶段门 |
| 物理表名 | project_stage_gate |
| 所属模块 | 项目 |
| 业务用途 | G1-G6阶段门决策及证据 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | UK1 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `gate_code` | 阶段门编码 | varchar | 10 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | G4 | 阶段门编码 |
| 4 | `status` | 阶段门状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 阶段门状态 |
| 5 | `decision` | 决策结果 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 决策结果 |
| 6 | `decided_by` | 决策人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 决策人主键 |
| 7 | `decided_at` | 决策时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 决策时间 |
| 8 | `evidence_summary` | 证据摘要 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 证据摘要 |
| 9 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 43. 项目状态历史（`project_status_history`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目状态历史 |
| 物理表名 | project_status_history |
| 所属模块 | 项目 |
| 业务用途 | 不可变保存项目状态和阶段门变化 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `from_status` | 原状态 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 原状态 |
| 4 | `to_status` | 新状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 新状态 |
| 5 | `from_gate` | 原阶段门 | varchar | 10 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 原阶段门 |
| 6 | `to_gate` | 新阶段门 | varchar | 10 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 新阶段门 |
| 7 | `changed_by` | 变更人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 变更人主键 |
| 8 | `changed_at` | 变更时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 变更时间 |
| 9 | `reason` | 变更原因 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 变更原因 |

## 44. 项目成员（`project_member`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目成员 |
| 物理表名 | project_member |
| 所属模块 | 项目 |
| 业务用途 | 项目与员工多对多、角色和有效期 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | UK1 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `member_role` | 项目角色 | varchar | 50 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 项目角色 |
| 5 | `allocation_rate` | 投入比例 | numeric | 5,2 | 是 | 100 | 否 | - | 否 | 否 | 否 | ERP | - | 投入比例 |
| 6 | `start_date` | 加入日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 加入日期 |
| 7 | `end_date` | 退出日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 退出日期 |
| 8 | `status` | 成员状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 成员状态 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 45. 项目里程碑（`project_milestone`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目里程碑 |
| 物理表名 | project_milestone |
| 所属模块 | 项目 |
| 业务用途 | 项目计划与实际里程碑 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `code` | 里程碑编码 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 里程碑编码 |
| 4 | `name` | 里程碑名称 | varchar | 200 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 里程碑名称 |
| 5 | `planned_date` | 计划日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计划日期 |
| 6 | `actual_date` | 实际完成日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 实际完成日期 |
| 7 | `status` | 状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `owner_user_id` | 负责人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 负责人主键 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 46. 项目风险问题（`project_risk_issue`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目风险问题 |
| 物理表名 | project_risk_issue |
| 所属模块 | 项目 |
| 业务用途 | 统一记录风险与问题及关闭结果 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `record_type` | 记录类型 | varchar | 20 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | RISK | 记录类型 |
| 4 | `title` | 标题 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 标题 |
| 5 | `description` | 描述 | text | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 描述 |
| 6 | `probability` | 发生概率 | varchar | 20 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 发生概率 |
| 7 | `impact` | 影响等级 | varchar | 20 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 影响等级 |
| 8 | `owner_user_id` | 负责人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 负责人主键 |
| 9 | `status` | 状态 | varchar | 30 | 是 | OPEN | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 10 | `due_date` | 计划解决日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计划解决日期 |
| 11 | `closed_at` | 关闭时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 关闭时间 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 47. 项目工时（`project_worklog`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目工时 |
| 物理表名 | project_worklog |
| 所属模块 | 项目 |
| 业务用途 | 员工按日填报并审批的项目工时 |
| 数据来源 | ERP |
| 主数据归属 | 项目 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | UK1 | 是 | 否 | ERP | - | 项目主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `work_date` | 工作日期 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 工作日期 |
| 5 | `hours` | 工时 | numeric | 6,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 工时 |
| 6 | `work_type` | 工时类型 | varchar | 30 | 是 | NORMAL | 否 | - | 否 | 是 | 否 | ERP | - | 工时类型 |
| 7 | `description` | 工作说明 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 工作说明 |
| 8 | `status` | 状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 48. 班次（`time_shift`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 班次 |
| 物理表名 | time_shift |
| 所属模块 | 考勤工时 |
| 业务用途 | 考勤班次及标准时段 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `code` | 班次编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 班次编码 |
| 4 | `name` | 班次名称 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 班次名称 |
| 5 | `start_time` | 上班时间 | time | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 上班时间 |
| 6 | `end_time` | 下班时间 | time | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 下班时间 |
| 7 | `cross_day` | 是否跨日 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否跨日 |
| 8 | `standard_hours` | 标准工时 | numeric | 6,2 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 标准工时 |
| 9 | `grace_minutes` | 迟到宽限分钟 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 迟到宽限分钟 |
| 10 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 49. 员工班次安排（`time_employee_shift_assignment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 员工班次安排 |
| 物理表名 | time_employee_shift_assignment |
| 所属模块 | 考勤工时 |
| 业务用途 | 员工班次的生效区间 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `shift_id` | 班次主键 | bigint | - | 是 | - | 否 | time_shift.id | 否 | 是 | 否 | ERP | - | 班次主键 |
| 4 | `effective_from` | 生效日期 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 生效日期 |
| 5 | `effective_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 失效日期 |
| 6 | `source` | 来源 | varchar | 30 | 是 | MANUAL | 否 | - | 否 | 否 | 否 | ERP | - | 来源 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 50. 原始打卡流水（`time_punch_raw`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 原始打卡流水 |
| 物理表名 | time_punch_raw |
| 所属模块 | 考勤工时 |
| 业务用途 | 原样保存飞书打卡事实并支持重算 |
| 数据来源 | 飞书考勤 |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 至少5年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `sync_batch_id` | 同步批次主键 | bigint | - | 是 | - | 否 | integration_sync_batch.id | 否 | 是 | 否 | ERP | - | 同步批次主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 否 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `tenant_id` | 飞书租户主键 | bigint | - | 是 | - | 否 | integration_feishu_tenant.id | UK1 | 是 | 否 | ERP | - | 飞书租户主键 |
| 5 | `feishu_user_id` | 飞书用户标识 | varchar | 128 | 是 | - | 否 | - | 否 | 是 | 否 | 飞书 | - | 飞书用户标识 |
| 6 | `record_id` | 飞书打卡记录标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 飞书打卡记录标识 |
| 7 | `punch_time` | 打卡时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | 飞书 | - | 打卡时间 |
| 8 | `punch_type` | 打卡类型 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | 飞书 | - | 打卡类型 |
| 9 | `location_name` | 打卡地点 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | L3 | 飞书 | - | 打卡地点 |
| 10 | `device_id_hash` | 设备标识摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | L3 | 系统计算 | - | 设备标识摘要 |
| 11 | `raw_payload` | 原始响应 | jsonb | - | 是 | - | 否 | - | 否 | 否 | L4严格 | 飞书 | - | 仅用于审计/重放，不参与核心统计 |
| 12 | `payload_hash` | 原始响应摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | 系统计算 | - | 原始响应摘要 |
| 13 | `received_at` | 接收时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 接收时间 |

## 51. 请假记录（`time_leave_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 请假记录 |
| 物理表名 | time_leave_record |
| 所属模块 | 考勤工时 |
| 业务用途 | 员工请假区间、时长和审批来源 |
| 数据来源 | ERP/飞书审批 |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `leave_type` | 请假类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 请假类型 |
| 4 | `start_at` | 开始时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 开始时间 |
| 5 | `end_at` | 结束时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 结束时间 |
| 6 | `duration_hours` | 请假小时数 | numeric | 8,2 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 请假小时数 |
| 7 | `status` | 状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `source_instance_code` | 飞书审批实例编号 | varchar | 128 | 否 | - | 否 | - | UK1 | 是 | 否 | 飞书审批 | - | 飞书审批实例编号 |
| 9 | `approval_instance_id` | 本地审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 本地审批实例主键 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 52. 加班记录（`time_overtime_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 加班记录 |
| 物理表名 | time_overtime_record |
| 所属模块 | 考勤工时 |
| 业务用途 | 员工加班时段、时长和审批来源 |
| 数据来源 | ERP/飞书审批 |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `overtime_type` | 加班类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 加班类型 |
| 4 | `start_at` | 开始时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 开始时间 |
| 5 | `end_at` | 结束时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 结束时间 |
| 6 | `duration_hours` | 加班小时数 | numeric | 8,2 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 加班小时数 |
| 7 | `compensation_type` | 补偿方式 | varchar | 30 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | PAY | 补偿方式 |
| 8 | `status` | 状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `source_instance_code` | 飞书审批实例编号 | varchar | 128 | 否 | - | 否 | - | UK1 | 是 | 否 | 飞书审批 | - | 飞书审批实例编号 |
| 10 | `approval_instance_id` | 本地审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 本地审批实例主键 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 53. 补卡记录（`time_correction_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 补卡记录 |
| 物理表名 | time_correction_record |
| 所属模块 | 考勤工时 |
| 业务用途 | 缺卡补正申请及审批结果 |
| 数据来源 | ERP/飞书审批 |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `work_date` | 考勤日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 考勤日期 |
| 4 | `correction_type` | 补卡类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 补卡类型 |
| 5 | `corrected_time` | 补正时间 | timestamptz | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 补正时间 |
| 6 | `reason` | 补卡原因 | varchar | 500 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 补卡原因 |
| 7 | `status` | 状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `source_instance_code` | 飞书审批实例编号 | varchar | 128 | 否 | - | 否 | - | UK1 | 是 | 否 | 飞书审批 | - | 飞书审批实例编号 |
| 9 | `approval_instance_id` | 本地审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 本地审批实例主键 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 54. 每日考勤结果（`time_daily_result`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 每日考勤结果 |
| 物理表名 | time_daily_result |
| 所属模块 | 考勤工时 |
| 业务用途 | 按员工与日期生成的可追溯考勤计算结果 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 至少10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `work_date` | 考勤日期 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 考勤日期 |
| 4 | `shift_id` | 班次主键 | bigint | - | 否 | - | 否 | time_shift.id | 否 | 是 | 否 | ERP | - | 班次主键 |
| 5 | `first_in_at` | 首次上班打卡 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 首次上班打卡 |
| 6 | `last_out_at` | 最后下班打卡 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 最后下班打卡 |
| 7 | `worked_hours` | 实际出勤小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 实际出勤小时 |
| 8 | `leave_hours` | 请假小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 请假小时 |
| 9 | `overtime_hours` | 加班小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 加班小时 |
| 10 | `late_minutes` | 迟到分钟 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 迟到分钟 |
| 11 | `early_leave_minutes` | 早退分钟 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 早退分钟 |
| 12 | `result_status` | 结果状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 结果状态 |
| 13 | `calculation_version` | 计算规则版本 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计算规则版本 |
| 14 | `locked_at` | 锁定时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 锁定时间 |
| 15 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 16 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 17 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 18 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 19 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 20 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 55. 考勤异常（`time_exception`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 考勤异常 |
| 物理表名 | time_exception |
| 所属模块 | 考勤工时 |
| 业务用途 | 迟到、早退、缺卡等异常及处理 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `daily_result_id` | 每日考勤结果主键 | bigint | - | 是 | - | 否 | time_daily_result.id | 否 | 是 | 否 | ERP | - | 每日考勤结果主键 |
| 3 | `exception_type` | 异常类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 异常类型 |
| 4 | `minutes` | 影响分钟 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 影响分钟 |
| 5 | `status` | 处理状态 | varchar | 30 | 是 | OPEN | 否 | - | 否 | 是 | 否 | ERP | - | 处理状态 |
| 6 | `resolution` | 处理结论 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 处理结论 |
| 7 | `resolved_by` | 处理人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 处理人主键 |
| 8 | `resolved_at` | 处理时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 处理时间 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 56. 考勤人工调整（`time_manual_adjustment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 考勤人工调整 |
| 物理表名 | time_manual_adjustment |
| 所属模块 | 考勤工时 |
| 业务用途 | 不可变记录人工调整前后值、原因和审批 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `daily_result_id` | 每日考勤结果主键 | bigint | - | 是 | - | 否 | time_daily_result.id | 否 | 是 | 否 | ERP | - | 每日考勤结果主键 |
| 3 | `field_name` | 调整字段 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 调整字段 |
| 4 | `before_value` | 调整前值 | varchar | 255 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 调整前值 |
| 5 | `after_value` | 调整后值 | varchar | 255 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 调整后值 |
| 6 | `reason` | 调整原因 | varchar | 500 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 调整原因 |
| 7 | `adjusted_by` | 调整人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 调整人主键 |
| 8 | `adjusted_at` | 调整时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 调整时间 |
| 9 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |

## 57. 月度考勤汇总（`time_monthly_summary`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 月度考勤汇总 |
| 物理表名 | time_monthly_summary |
| 所属模块 | 考勤工时 |
| 业务用途 | 锁定后的月度考勤汇总，作为薪资输入 |
| 数据来源 | ERP |
| 主数据归属 | 考勤工时 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `month` | 考勤月份 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | 2026-08-01 | 考勤月份 |
| 4 | `scheduled_days` | 应出勤天数 | numeric | 6,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 应出勤天数 |
| 5 | `worked_days` | 实际出勤天数 | numeric | 6,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 实际出勤天数 |
| 6 | `leave_hours` | 请假小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 请假小时 |
| 7 | `overtime_hours` | 加班小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 加班小时 |
| 8 | `absence_hours` | 旷工小时 | numeric | 8,2 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 旷工小时 |
| 9 | `late_minutes` | 迟到分钟 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 迟到分钟 |
| 10 | `exception_count` | 异常数量 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 异常数量 |
| 11 | `status` | 汇总状态 | varchar | 30 | 是 | CALCULATED | 否 | - | 否 | 是 | 否 | ERP | - | 汇总状态 |
| 12 | `source_hash` | 来源明细摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 来源明细摘要 |
| 13 | `locked_at` | 锁定时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 锁定时间 |
| 14 | `locked_by` | 锁定人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 锁定人主键 |
| 15 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 16 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 17 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 18 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 19 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 20 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 58. 薪资方案（`payroll_plan`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 薪资方案 |
| 物理表名 | payroll_plan |
| 所属模块 | 薪资 |
| 业务用途 | 公司薪资计算方案及版本入口 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `code` | 方案编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 方案编码 |
| 4 | `name` | 方案名称 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 方案名称 |
| 5 | `effective_from` | 生效月份 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 生效月份 |
| 6 | `effective_to` | 失效月份 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效月份 |
| 7 | `status` | 状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 59. 薪资项目（`payroll_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 薪资项目 |
| 物理表名 | payroll_item |
| 所属模块 | 薪资 |
| 业务用途 | 基本工资、奖金、扣款、社保、个税等项目 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `code` | 项目编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 项目编码 |
| 3 | `name` | 项目名称 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 项目名称 |
| 4 | `item_type` | 项目类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | EARNING | 项目类型 |
| 5 | `taxable` | 是否计税 | boolean | - | 是 | true | 否 | - | 否 | 否 | 否 | ERP | - | 是否计税 |
| 6 | `affects_net_pay` | 是否影响实发 | boolean | - | 是 | true | 否 | - | 否 | 否 | 否 | ERP | - | 是否影响实发 |
| 7 | `precision_scale` | 计算小数位 | integer | - | 是 | 2 | 否 | - | 否 | 否 | 否 | ERP | - | 计算小数位 |
| 8 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 60. 方案薪资项目（`payroll_plan_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 方案薪资项目 |
| 物理表名 | payroll_plan_item |
| 所属模块 | 薪资 |
| 业务用途 | 薪资方案与项目、顺序和公式版本 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `plan_id` | 薪资方案主键 | bigint | - | 是 | - | 否 | payroll_plan.id | UK1 | 是 | 否 | ERP | - | 薪资方案主键 |
| 3 | `item_id` | 薪资项目主键 | bigint | - | 是 | - | 否 | payroll_item.id | UK1 | 是 | 否 | ERP | - | 薪资项目主键 |
| 4 | `sort_order` | 计算顺序 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 计算顺序 |
| 5 | `calculation_type` | 计算类型 | varchar | 30 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | FIXED | 计算类型 |
| 6 | `formula_expression` | 公式表达式 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 仅允许受控表达式，不执行任意代码 |
| 7 | `formula_version` | 公式版本 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 公式版本 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 61. 员工薪资配置（`payroll_employee_config`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 员工薪资配置 |
| 物理表名 | payroll_employee_config |
| 所属模块 | 薪资 |
| 业务用途 | 员工适用薪资方案和生效区间 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `plan_id` | 薪资方案主键 | bigint | - | 是 | - | 否 | payroll_plan.id | 否 | 是 | 否 | ERP | - | 薪资方案主键 |
| 4 | `effective_from` | 生效月份 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 生效月份 |
| 5 | `effective_to` | 失效月份 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 失效月份 |
| 6 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 62. 员工薪资项目配置（`payroll_employee_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 员工薪资项目配置 |
| 物理表名 | payroll_employee_item |
| 所属模块 | 薪资 |
| 业务用途 | 员工固定工资、津贴等项目的有效期配置 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employee_config_id` | 员工薪资配置主键 | bigint | - | 是 | - | 否 | payroll_employee_config.id | UK1 | 是 | 否 | ERP | - | 员工薪资配置主键 |
| 3 | `item_id` | 薪资项目主键 | bigint | - | 是 | - | 否 | payroll_item.id | UK1 | 是 | 否 | ERP | - | 薪资项目主键 |
| 4 | `amount` | 配置金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 配置金额 |
| 5 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 6 | `effective_from` | 生效月份 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 生效月份 |
| 7 | `effective_to` | 失效月份 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效月份 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 63. 薪资期间（`payroll_period`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 薪资期间 |
| 物理表名 | payroll_period |
| 所属模块 | 薪资 |
| 业务用途 | 公司月度薪资期间及关账状态 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 公司主键 |
| 3 | `month` | 薪资月份 | date | - | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 薪资月份 |
| 4 | `status` | 期间状态 | varchar | 30 | 是 | OPEN | 否 | - | 否 | 是 | 否 | ERP | - | 期间状态 |
| 5 | `attendance_cutoff_at` | 考勤截止时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 考勤截止时间 |
| 6 | `locked_at` | 关账时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 关账时间 |
| 7 | `locked_by` | 关账人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 关账人主键 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 64. 薪资批次（`payroll_batch`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 薪资批次 |
| 物理表名 | payroll_batch |
| 所属模块 | 薪资 |
| 业务用途 | 某期间的一次计算、复核、审批和发放批次 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `period_id` | 薪资期间主键 | bigint | - | 是 | - | 否 | payroll_period.id | 否 | 是 | 否 | ERP | - | 薪资期间主键 |
| 3 | `batch_no` | 批次编号 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 批次编号 |
| 4 | `calculation_version` | 计算版本 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计算版本 |
| 5 | `status` | 批次状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 批次状态 |
| 6 | `total_gross` | 应发合计 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L4严格 | ERP | - | 由工资单明细汇总，不作为独立事实 |
| 7 | `total_deduction` | 扣款合计 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L4严格 | ERP | - | 由工资单明细汇总 |
| 8 | `total_net` | 实发合计 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L4严格 | ERP | - | 由工资单明细汇总 |
| 9 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 10 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 11 | `locked_at` | 锁定时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 锁定时间 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 65. 工资单（`payroll_payslip`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 工资单 |
| 物理表名 | payroll_payslip |
| 所属模块 | 薪资 |
| 业务用途 | 员工月度薪资不可变版本快照 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `batch_id` | 薪资批次主键 | bigint | - | 是 | - | 否 | payroll_batch.id | UK1 | 是 | 否 | ERP | - | 薪资批次主键 |
| 3 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | UK1 | 是 | 否 | ERP | - | 任职关系主键 |
| 4 | `revision_no` | 版本号 | integer | - | 是 | 1 | 否 | - | UK1 | 否 | 否 | ERP | - | 版本号 |
| 5 | `is_current` | 是否当前版本 | boolean | - | 是 | true | 否 | - | 否 | 是 | 否 | ERP | - | 是否当前版本 |
| 6 | `employee_no_snapshot` | 员工编号快照 | varchar | 64 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 员工编号快照 |
| 7 | `employee_name_snapshot` | 员工姓名快照 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 员工姓名快照 |
| 8 | `department_name_snapshot` | 部门名称快照 | varchar | 200 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 部门名称快照 |
| 9 | `gross_amount` | 应发金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 应发金额 |
| 10 | `deduction_amount` | 扣款金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 扣款金额 |
| 11 | `net_amount` | 实发金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 实发金额 |
| 12 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 13 | `attendance_summary_id` | 考勤汇总主键 | bigint | - | 否 | - | 否 | time_monthly_summary.id | 否 | 是 | 否 | ERP | - | 考勤汇总主键 |
| 14 | `status` | 工资单状态 | varchar | 30 | 是 | CALCULATED | 否 | - | 否 | 是 | 否 | ERP | - | 工资单状态 |
| 15 | `locked_at` | 锁定时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 锁定时间 |
| 16 | `snapshot_hash` | 快照摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 快照摘要 |
| 17 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 18 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 19 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 20 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 21 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 22 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 66. 工资单项目（`payroll_payslip_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 工资单项目 |
| 物理表名 | payroll_payslip_item |
| 所属模块 | 薪资 |
| 业务用途 | 工资单各计算项目、来源与公式快照 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `payslip_id` | 工资单主键 | bigint | - | 是 | - | 否 | payroll_payslip.id | UK1 | 是 | 否 | ERP | - | 工资单主键 |
| 3 | `item_id` | 薪资项目主键 | bigint | - | 是 | - | 否 | payroll_item.id | UK1 | 是 | 否 | ERP | - | 薪资项目主键 |
| 4 | `item_code_snapshot` | 项目编码快照 | varchar | 64 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 项目编码快照 |
| 5 | `item_name_snapshot` | 项目名称快照 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 项目名称快照 |
| 6 | `amount` | 金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 金额 |
| 7 | `source_type` | 来源类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 来源类型 |
| 8 | `source_id` | 来源记录主键 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 跨考勤/奖金/手工调整的多态追溯标识 |
| 9 | `formula_snapshot` | 公式快照 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 公式快照 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |

## 67. 薪资调整（`payroll_adjustment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 薪资调整 |
| 物理表名 | payroll_adjustment |
| 所属模块 | 薪资 |
| 业务用途 | 奖金、补贴、扣款、个税社保修正及完整调整历史 |
| 数据来源 | ERP |
| 主数据归属 | 薪资 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `employment_id` | 任职关系主键 | uuid | - | 是 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 3 | `period_id` | 薪资期间主键 | bigint | - | 是 | - | 否 | payroll_period.id | 否 | 是 | 否 | ERP | - | 薪资期间主键 |
| 4 | `item_id` | 薪资项目主键 | bigint | - | 是 | - | 否 | payroll_item.id | 否 | 是 | 否 | ERP | - | 薪资项目主键 |
| 5 | `adjustment_type` | 调整类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 调整类型 |
| 6 | `amount` | 调整金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 调整金额 |
| 7 | `reason` | 调整原因 | varchar | 500 | 是 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 调整原因 |
| 8 | `status` | 状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 9 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 10 | `created_by` | 调整人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 调整人主键 |
| 11 | `created_at` | 调整时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 调整时间 |

## 68. 合同（`contract_contract`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 合同 |
| 物理表名 | contract_contract |
| 所属模块 | 合同财务 |
| 业务用途 | 客户合同主记录与当前版本状态 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `company_id` | 签约公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | UK1 | 是 | 否 | ERP | - | 签约公司主键 |
| 3 | `contract_no` | 合同编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 合同编号 |
| 4 | `customer_id` | 客户主键 | bigint | - | 是 | - | 否 | crm_customer.id | 否 | 是 | 否 | ERP | - | 客户主键 |
| 5 | `name` | 合同名称 | varchar | 200 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 合同名称 |
| 6 | `contract_type` | 合同类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 合同类型 |
| 7 | `status` | 合同状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 合同状态 |
| 8 | `current_revision_no` | 当前版本号 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 当前版本号 |
| 9 | `signed_date` | 签署日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 签署日期 |
| 10 | `effective_date` | 生效日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 生效日期 |
| 11 | `expiry_date` | 到期日期 | date | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 到期日期 |
| 12 | `total_amount` | 合同含税总额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 合同含税总额 |
| 13 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 14 | `owner_user_id` | 合同负责人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 合同负责人主键 |
| 15 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 16 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 17 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 18 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 19 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 20 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 69. 合同版本（`contract_revision`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 合同版本 |
| 物理表名 | contract_revision |
| 所属模块 | 合同财务 |
| 业务用途 | 不可变保存每次合同修订内容和金额 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `contract_id` | 合同主键 | bigint | - | 是 | - | 否 | contract_contract.id | UK1 | 是 | 否 | ERP | - | 合同主键 |
| 3 | `revision_no` | 版本号 | integer | - | 是 | - | 否 | - | UK1 | 否 | 否 | ERP | - | 版本号 |
| 4 | `revision_type` | 修订类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 修订类型 |
| 5 | `amount` | 版本含税金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 版本含税金额 |
| 6 | `tax_rate` | 税率 | numeric | 7,4 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 税率 |
| 7 | `content_hash` | 合同内容摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 合同内容摘要 |
| 8 | `file_object_id` | 合同文件主键 | bigint | - | 否 | - | 否 | file_object.id | 否 | 是 | 否 | ERP | - | 合同文件主键 |
| 9 | `effective_at` | 版本生效时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 版本生效时间 |
| 10 | `approved_by` | 批准人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 批准人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 创建时间 |

## 70. 合同项目关联（`contract_project_link`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 合同项目关联 |
| 物理表名 | contract_project_link |
| 所属模块 | 合同财务 |
| 业务用途 | 支持一个项目多合同、一个框架合同多项目 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `contract_id` | 合同主键 | bigint | - | 是 | - | 否 | contract_contract.id | UK1 | 是 | 否 | ERP | - | 合同主键 |
| 3 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | UK1 | 是 | 否 | ERP | - | 项目主键 |
| 4 | `allocation_amount` | 分配金额 | numeric | 19,4 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 分配金额 |
| 5 | `effective_from` | 生效日期 | date | - | 是 | current_date | 否 | - | 否 | 否 | 否 | ERP | - | 生效日期 |
| 6 | `effective_to` | 失效日期 | date | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失效日期 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 71. 项目验收（`acceptance_acceptance`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 项目验收 |
| 物理表名 | acceptance_acceptance |
| 所属模块 | 合同财务 |
| 业务用途 | 项目/合同的分批验收单与可结算金额 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `acceptance_no` | 验收单编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 验收单编号 |
| 3 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 4 | `contract_id` | 合同主键 | bigint | - | 是 | - | 否 | contract_contract.id | 否 | 是 | 否 | ERP | - | 合同主键 |
| 5 | `contract_revision_id` | 合同版本主键 | bigint | - | 否 | - | 否 | contract_revision.id | 否 | 是 | 否 | ERP | - | 合同版本主键 |
| 6 | `batch_no` | 验收批次号 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 验收批次号 |
| 7 | `submitted_at` | 提交验收时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 提交验收时间 |
| 8 | `accepted_at` | 验收通过时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 验收通过时间 |
| 9 | `accepted_amount` | 验收含税金额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 由验收明细汇总 |
| 10 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 11 | `status` | 验收状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 验收状态 |
| 12 | `customer_contact_id` | 客户验收人主键 | bigint | - | 否 | - | 否 | crm_customer_contact.id | 否 | 是 | 否 | ERP | - | 客户验收人主键 |
| 13 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 14 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 15 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 16 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 17 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 18 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 19 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 72. 验收明细（`acceptance_item`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 验收明细 |
| 物理表名 | acceptance_item |
| 所属模块 | 合同财务 |
| 业务用途 | 分项记录验收内容、数量和金额 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `acceptance_id` | 验收单主键 | bigint | - | 是 | - | 否 | acceptance_acceptance.id | UK1 | 是 | 否 | ERP | - | 验收单主键 |
| 3 | `line_no` | 行号 | integer | - | 是 | - | 否 | - | UK1 | 否 | 否 | ERP | - | 行号 |
| 4 | `item_name` | 验收项名称 | varchar | 200 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 验收项名称 |
| 5 | `quantity` | 验收数量 | numeric | 19,4 | 是 | 1 | 否 | - | 否 | 否 | 否 | ERP | - | 验收数量 |
| 6 | `unit` | 计量单位 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 计量单位 |
| 7 | `unit_price` | 含税单价 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 含税单价 |
| 8 | `amount` | 含税金额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 含税金额 |
| 9 | `status` | 明细状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 明细状态 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 73. 开票申请（`finance_invoice_application`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 开票申请 |
| 物理表名 | finance_invoice_application |
| 所属模块 | 合同财务 |
| 业务用途 | 按验收单分次申请开票 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `application_no` | 申请编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 申请编号 |
| 3 | `acceptance_id` | 验收单主键 | bigint | - | 是 | - | 否 | acceptance_acceptance.id | 否 | 是 | 否 | ERP | - | 验收单主键 |
| 4 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 5 | `contract_id` | 合同主键 | bigint | - | 是 | - | 否 | contract_contract.id | 否 | 是 | 否 | ERP | - | 合同主键 |
| 6 | `applicant_user_id` | 申请人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 申请人主键 |
| 7 | `requested_amount` | 申请含税金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 申请含税金额 |
| 8 | `tax_rate` | 税率 | numeric | 7,4 | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 税率 |
| 9 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 10 | `status` | 申请状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 申请状态 |
| 11 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 74. 发票（`finance_invoice`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 发票 |
| 物理表名 | finance_invoice |
| 所属模块 | 合同财务 |
| 业务用途 | 已开票事实、红字发票和作废状态 |
| 数据来源 | ERP/财务系统 |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `invoice_application_id` | 开票申请主键 | bigint | - | 否 | - | 否 | finance_invoice_application.id | 否 | 是 | 否 | ERP | - | 开票申请主键 |
| 3 | `invoice_no` | 发票号码 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 发票号码 |
| 4 | `invoice_code` | 发票代码 | varchar | 100 | 否 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 发票代码 |
| 5 | `invoice_type` | 发票类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发票类型 |
| 6 | `original_invoice_id` | 原发票主键 | bigint | - | 否 | - | 否 | finance_invoice.id | 否 | 是 | 否 | ERP | - | 红冲时指向原蓝票 |
| 7 | `issued_date` | 开票日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 开票日期 |
| 8 | `amount_excluding_tax` | 不含税金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 不含税金额 |
| 9 | `tax_amount` | 税额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 税额 |
| 10 | `amount_including_tax` | 含税金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 含税金额 |
| 11 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 12 | `status` | 发票状态 | varchar | 30 | 是 | ISSUED | 否 | - | 否 | 是 | 否 | ERP | - | 发票状态 |
| 13 | `file_object_id` | 发票文件主键 | bigint | - | 否 | - | 否 | file_object.id | 否 | 是 | 否 | ERP | - | 发票文件主键 |
| 14 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 15 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 16 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 17 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 18 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 19 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 75. 应收款（`finance_receivable`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 应收款 |
| 物理表名 | finance_receivable |
| 所属模块 | 合同财务 |
| 业务用途 | 形成可核销应收及到期状态 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `receivable_no` | 应收编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 应收编号 |
| 3 | `project_id` | 项目主键 | bigint | - | 是 | - | 否 | project_project.id | 否 | 是 | 否 | ERP | - | 项目主键 |
| 4 | `contract_id` | 合同主键 | bigint | - | 是 | - | 否 | contract_contract.id | 否 | 是 | 否 | ERP | - | 合同主键 |
| 5 | `acceptance_id` | 验收单主键 | bigint | - | 否 | - | 否 | acceptance_acceptance.id | 否 | 是 | 否 | ERP | - | 验收单主键 |
| 6 | `invoice_id` | 发票主键 | bigint | - | 否 | - | 否 | finance_invoice.id | 否 | 是 | 否 | ERP | - | 发票主键 |
| 7 | `due_date` | 到期日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 到期日期 |
| 8 | `original_amount` | 原始应收金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 原始应收金额 |
| 9 | `settled_amount` | 已核销金额 | numeric | 19,4 | 是 | 0 | 否 | - | 否 | 否 | L3 | ERP | - | 由回款核销明细汇总 |
| 10 | `outstanding_amount` | 未收金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 原始应收-有效核销-冲销调整 |
| 11 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 12 | `status` | 应收状态 | varchar | 30 | 是 | OPEN | 否 | - | 否 | 是 | 否 | ERP | - | 应收状态 |
| 13 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 14 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 15 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 16 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 17 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 18 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 76. 回款（`finance_receipt`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 回款 |
| 物理表名 | finance_receipt |
| 所属模块 | 合同财务 |
| 业务用途 | 银行到账/回款事实，一笔可核销多笔应收 |
| 数据来源 | ERP/财务系统 |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `receipt_no` | 回款编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 回款编号 |
| 3 | `company_id` | 收款公司主键 | uuid | - | 是 | - | 否 | organization_legal_entity.id | 否 | 是 | 否 | ERP | - | 收款公司主键 |
| 4 | `customer_id` | 付款客户主键 | bigint | - | 是 | - | 否 | crm_customer.id | 否 | 是 | 否 | ERP | - | 付款客户主键 |
| 5 | `received_date` | 到账日期 | date | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 到账日期 |
| 6 | `amount` | 到账金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 到账金额 |
| 7 | `unallocated_amount` | 未核销金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 到账金额-有效核销金额 |
| 8 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 9 | `bank_reference` | 银行流水号 | varchar | 128 | 否 | - | 否 | - | UK2 | 是 | L4严格 | ERP | - | 银行流水号 |
| 10 | `status` | 回款状态 | varchar | 30 | 是 | RECEIVED | 否 | - | 否 | 是 | 否 | ERP | - | 回款状态 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 77. 回款核销（`finance_receipt_allocation`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 回款核销 |
| 物理表名 | finance_receipt_allocation |
| 所属模块 | 合同财务 |
| 业务用途 | 回款与应收多对多核销明细 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `receipt_id` | 回款主键 | bigint | - | 是 | - | 否 | finance_receipt.id | UK1 | 是 | 否 | ERP | - | 回款主键 |
| 3 | `receivable_id` | 应收主键 | bigint | - | 是 | - | 否 | finance_receivable.id | UK1 | 是 | 否 | ERP | - | 应收主键 |
| 4 | `allocation_no` | 核销序号 | integer | - | 是 | 1 | 否 | - | UK1 | 否 | 否 | ERP | - | 核销序号 |
| 5 | `allocated_amount` | 核销金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 核销金额 |
| 6 | `allocated_at` | 核销时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 核销时间 |
| 7 | `allocated_by` | 核销人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 核销人主键 |
| 8 | `status` | 核销状态 | varchar | 30 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 核销状态 |
| 9 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 10 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 11 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 12 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 13 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 14 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 78. 财务冲销调整（`finance_financial_adjustment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 财务冲销调整 |
| 物理表名 | finance_financial_adjustment |
| 所属模块 | 合同财务 |
| 业务用途 | 记录作废、红冲、退款、坏账和核销撤销，不覆盖原记录 |
| 数据来源 | ERP |
| 主数据归属 | 合同财务 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `adjustment_no` | 调整编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 调整编号 |
| 3 | `object_type` | 对象类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | RECEIVABLE | 对象类型 |
| 4 | `object_id` | 对象主键 | bigint | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 多态引用，由结算服务校验 |
| 5 | `adjustment_type` | 调整类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | WRITE_OFF | 调整类型 |
| 6 | `amount` | 调整金额 | numeric | 19,4 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 调整金额 |
| 7 | `currency` | 币种 | char | 3 | 是 | CNY | 否 | - | 否 | 否 | 否 | ERP | - | 币种 |
| 8 | `reason` | 调整原因 | varchar | 500 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 调整原因 |
| 9 | `source_adjustment_id` | 原调整主键 | bigint | - | 否 | - | 否 | finance_financial_adjustment.id | 否 | 是 | 否 | ERP | - | 反冲时形成链 |
| 10 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 11 | `created_by` | 操作人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 操作人主键 |
| 12 | `created_at` | 操作时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 操作时间 |

## 79. 审批定义（`approval_definition`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 审批定义 |
| 物理表名 | approval_definition |
| 所属模块 | 审批 |
| 业务用途 | 轻量审批流程的稳定标识和当前版本 |
| 数据来源 | ERP |
| 主数据归属 | 审批 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `code` | 审批定义编码 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 审批定义编码 |
| 3 | `name` | 审批名称 | varchar | 100 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 审批名称 |
| 4 | `business_type` | 业务类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务类型 |
| 5 | `current_version` | 当前版本号 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 当前版本号 |
| 6 | `status` | 状态 | varchar | 30 | 是 | DRAFT | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 7 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 8 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 9 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 10 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 11 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 12 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 80. 审批定义版本（`approval_definition_version`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 审批定义版本 |
| 物理表名 | approval_definition_version |
| 所属模块 | 审批 |
| 业务用途 | 不可变保存节点、条件、会签/或签规则 |
| 数据来源 | ERP |
| 主数据归属 | 审批 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `definition_id` | 审批定义主键 | bigint | - | 是 | - | 否 | approval_definition.id | UK1 | 是 | 否 | ERP | - | 审批定义主键 |
| 3 | `version_no` | 版本号 | integer | - | 是 | - | 否 | - | UK1 | 否 | 否 | ERP | - | 版本号 |
| 4 | `definition_json` | 审批定义快照 | jsonb | - | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 配置文档，不用于核心经营统计 |
| 5 | `definition_hash` | 定义摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 定义摘要 |
| 6 | `published_by` | 发布人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 发布人主键 |
| 7 | `published_at` | 发布时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发布时间 |

## 81. 审批实例（`approval_instance`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 审批实例 |
| 物理表名 | approval_instance |
| 所属模块 | 审批 |
| 业务用途 | 审批运行实例；不拥有领域业务状态 |
| 数据来源 | ERP |
| 主数据归属 | 审批 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `instance_no` | 实例编号 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 实例编号 |
| 3 | `definition_version_id` | 审批定义版本主键 | bigint | - | 是 | - | 否 | approval_definition_version.id | 否 | 是 | 否 | ERP | - | 审批定义版本主键 |
| 4 | `business_type` | 业务对象类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务对象类型 |
| 5 | `business_id` | 业务对象主键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 多态引用，由目标模块服务校验 |
| 6 | `applicant_user_id` | 申请人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 申请人主键 |
| 7 | `status` | 实例状态 | varchar | 30 | 是 | RUNNING | 否 | - | 否 | 是 | 否 | ERP | - | 实例状态 |
| 8 | `submitted_at` | 提交时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 提交时间 |
| 9 | `completed_at` | 完成时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 完成时间 |
| 10 | `idempotency_key` | 幂等键 | varchar | 128 | 是 | - | 否 | - | UK2 | 是 | 否 | ERP | - | 幂等键 |
| 11 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 12 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 13 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 14 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 15 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 16 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 82. 审批任务（`approval_task`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 审批任务 |
| 物理表名 | approval_task |
| 所属模块 | 审批 |
| 业务用途 | 实例节点待办、受理人和完成结果 |
| 数据来源 | ERP |
| 主数据归属 | 审批 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `instance_id` | 审批实例主键 | bigint | - | 是 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 3 | `node_key` | 节点键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 节点键 |
| 4 | `assignee_user_id` | 审批人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 审批人主键 |
| 5 | `assignee_group_id` | 候选角色组主键 | bigint | - | 否 | - | 否 | auth_group.id | 否 | 是 | 否 | ERP | - | 候选角色组主键 |
| 6 | `task_type` | 任务类型 | varchar | 20 | 是 | APPROVAL | 否 | - | 否 | 否 | 否 | ERP | - | 任务类型 |
| 7 | `status` | 任务状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 任务状态 |
| 8 | `due_at` | 截止时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 截止时间 |
| 9 | `completed_at` | 完成时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 完成时间 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 83. 审批动作（`approval_action`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 审批动作 |
| 物理表名 | approval_action |
| 所属模块 | 审批 |
| 业务用途 | 不可变记录同意、驳回、撤回、转交、加签 |
| 数据来源 | ERP |
| 主数据归属 | 审批 |
| 数据保留期限 | 永久 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `instance_id` | 审批实例主键 | bigint | - | 是 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 3 | `task_id` | 审批任务主键 | bigint | - | 否 | - | 否 | approval_task.id | 否 | 是 | 否 | ERP | - | 审批任务主键 |
| 4 | `action_type` | 动作类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 动作类型 |
| 5 | `operator_user_id` | 操作人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 操作人主键 |
| 6 | `comment` | 审批意见 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 审批意见 |
| 7 | `acted_at` | 动作时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 动作时间 |
| 8 | `idempotency_key` | 幂等键 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 幂等键 |

## 84. 文件对象（`file_object`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 文件对象 |
| 物理表名 | file_object |
| 所属模块 | 文件 |
| 业务用途 | 全局TOS对象元数据、完整性与密级 |
| 数据来源 | Django Storage/TOS |
| 主数据归属 | 文件 |
| 数据保留期限 | 随业务附件策略 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `storage_backend` | 存储后端 | varchar | 30 | 是 | TOS | 否 | - | 否 | 是 | 否 | ERP | - | 存储后端 |
| 3 | `bucket` | TOS存储桶 | varchar | 128 | 是 | - | 否 | - | 否 | 否 | L2 | ERP | - | TOS存储桶 |
| 4 | `object_key` | 对象键 | varchar | 1024 | 是 | - | 否 | - | UK1 | 是 | L3 | ERP | - | 不保存永久公开URL |
| 5 | `original_filename` | 原文件名 | varchar | 255 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 原文件名 |
| 6 | `content_type` | MIME类型 | varchar | 128 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | MIME类型 |
| 7 | `size_bytes` | 文件大小字节 | bigint | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 文件大小字节 |
| 8 | `sha256` | 内容摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 内容摘要 |
| 9 | `classification` | 密级 | varchar | 30 | 是 | INTERNAL | 否 | - | 否 | 是 | 否 | ERP | - | 密级 |
| 10 | `encryption_mode` | 加密方式 | varchar | 30 | 是 | SSE | 否 | - | 否 | 否 | L3 | ERP | - | 加密方式 |
| 11 | `uploaded_by` | 上传人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 上传人主键 |
| 12 | `uploaded_at` | 上传时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 上传时间 |
| 13 | `deleted_at` | 删除时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 删除时间 |

## 85. 业务附件（`business_attachment`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 业务附件 |
| 物理表名 | business_attachment |
| 所属模块 | 文件 |
| 业务用途 | 将文件对象挂到客户、项目、合同、验收等业务对象 |
| 数据来源 | ERP |
| 主数据归属 | 文件 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `file_object_id` | 文件对象主键 | bigint | - | 是 | - | 否 | file_object.id | UK1 | 是 | 否 | ERP | - | 文件对象主键 |
| 3 | `business_type` | 业务对象类型 | varchar | 50 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 业务对象类型 |
| 4 | `business_id` | 业务对象主键 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 多态引用，服务层校验对象存在和访问权 |
| 5 | `attachment_type` | 附件类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 附件类型 |
| 6 | `sort_order` | 排序号 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 排序号 |
| 7 | `description` | 说明 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 说明 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 86. 通知消息（`notification_message`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 通知消息 |
| 物理表名 | notification_message |
| 所属模块 | 通知 |
| 业务用途 | 业务事件生成的通知正文与渠道策略 |
| 数据来源 | ERP |
| 主数据归属 | 通知 |
| 数据保留期限 | 3年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `event_type` | 业务事件类型 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务事件类型 |
| 3 | `business_type` | 业务对象类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务对象类型 |
| 4 | `business_id` | 业务对象主键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务对象主键 |
| 5 | `title` | 通知标题 | varchar | 200 | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 通知标题 |
| 6 | `content` | 通知正文 | text | - | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 不得写入工资、证件等敏感明文 |
| 7 | `priority` | 优先级 | varchar | 20 | 是 | NORMAL | 否 | - | 否 | 否 | 否 | ERP | - | 优先级 |
| 8 | `idempotency_key` | 幂等键 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 幂等键 |
| 9 | `status` | 状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 10 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 11 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 12 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 13 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 14 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 15 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 87. 通知投递（`notification_delivery`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 通知投递 |
| 物理表名 | notification_delivery |
| 所属模块 | 通知 |
| 业务用途 | 每个收件人与渠道的投递、重试结果 |
| 数据来源 | ERP |
| 主数据归属 | 通知 |
| 数据保留期限 | 3年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `message_id` | 通知消息主键 | bigint | - | 是 | - | 否 | notification_message.id | 否 | 是 | 否 | ERP | - | 通知消息主键 |
| 3 | `recipient_user_id` | 收件人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 收件人主键 |
| 4 | `channel` | 渠道 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | FEISHU | 渠道 |
| 5 | `external_recipient_id` | 外部收件人标识 | varchar | 128 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 外部收件人标识 |
| 6 | `status` | 投递状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 投递状态 |
| 7 | `attempt_count` | 尝试次数 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 尝试次数 |
| 8 | `sent_at` | 发送时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发送时间 |
| 9 | `error_code` | 错误码 | varchar | 100 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 错误码 |
| 10 | `error_summary` | 错误摘要 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 错误摘要 |

## 88. 飞书租户（`integration_feishu_tenant`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 飞书租户 |
| 物理表名 | integration_feishu_tenant |
| 所属模块 | 飞书集成 |
| 业务用途 | 飞书租户与本地默认公司映射 |
| 数据来源 | 飞书 |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `tenant_key` | 飞书租户标识 | varchar | 64 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 飞书租户标识 |
| 3 | `tenant_name` | 租户名称 | varchar | 200 | 是 | - | 否 | - | 否 | 否 | 否 | 飞书 | - | 租户名称 |
| 4 | `default_company_id` | 默认公司主键 | uuid | - | 否 | - | 否 | organization_legal_entity.id | 否 | 是 | 否 | ERP | - | 单租户多法人时只作兜底，不能替代员工公司匹配 |
| 5 | `is_primary` | 是否主租户 | boolean | - | 是 | false | 否 | - | 否 | 否 | 否 | ERP | - | 是否主租户 |
| 6 | `status` | 状态 | varchar | 20 | 是 | ACTIVE | 否 | - | 否 | 是 | 否 | ERP | - | 状态 |
| 7 | `last_synced_at` | 最近同步时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 最近同步时间 |
| 8 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 9 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 10 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 11 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 12 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 13 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 89. 集成事件收件箱（`integration_inbox_event`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 集成事件收件箱 |
| 物理表名 | integration_inbox_event |
| 所属模块 | 飞书集成 |
| 业务用途 | 飞书Webhook等外部事件的幂等接收与重试入口 |
| 数据来源 | 飞书Webhook/外部系统 |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 5年 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `tenant_id` | 飞书租户主键 | bigint | - | 否 | - | 否 | integration_feishu_tenant.id | 否 | 是 | 否 | 本次补充 | - | 飞书租户主键 |
| 3 | `provider` | 提供方 | varchar | 30 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | FEISHU | 提供方 |
| 4 | `event_id` | 外部事件编号 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 外部系统 | - | 外部事件编号 |
| 5 | `event_type` | 事件类型 | varchar | 100 | 是 | - | 否 | - | 否 | 是 | 否 | 外部系统 | - | 事件类型 |
| 6 | `payload_hash` | 载荷摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | 系统计算 | - | 载荷摘要 |
| 7 | `raw_payload` | 原始事件载荷 | jsonb | - | 是 | - | 否 | - | 否 | 否 | L4严格 | 外部系统 | - | 仅审计/重放，不参与核心查询 |
| 8 | `status` | 处理状态 | varchar | 30 | 是 | RECEIVED | 否 | - | 否 | 是 | 否 | ERP | - | 处理状态 |
| 9 | `retry_count` | 重试次数 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 重试次数 |
| 10 | `received_at` | 接收时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | ERP | - | 接收时间 |
| 11 | `processed_at` | 处理完成时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 处理完成时间 |
| 12 | `error_message` | 脱敏错误摘要 | text | - | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 脱敏错误摘要 |

## 90. 外部来源记录绑定（`integration_source_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 外部来源记录绑定 |
| 物理表名 | integration_source_record |
| 所属模块 | 飞书集成 |
| 业务用途 | 保存旧飞书多维表格记录与人员/任职的来源映射 |
| 数据来源 | 飞书多维表格 |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 永久 |
| 敏感等级 | L3敏感 |
| 现状 | 原设计已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | uuid | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `provider` | 提供方 | varchar | 30 | 是 | FEISHU_BASE | 否 | - | 否 | 是 | 否 | ERP | - | 提供方 |
| 3 | `base_token` | 多维表格标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 多维表格标识 |
| 4 | `table_id` | 数据表标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 数据表标识 |
| 5 | `record_id` | 记录标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 记录标识 |
| 6 | `person_id` | 人员主键 | uuid | - | 否 | - | 否 | hr_person.id | 否 | 是 | 否 | ERP | - | 人员主键 |
| 7 | `employment_id` | 任职关系主键 | uuid | - | 否 | - | 否 | hr_employment.id | 否 | 是 | 否 | ERP | - | 任职关系主键 |
| 8 | `source_employee_no` | 来源员工编号 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | 飞书 | - | 来源员工编号 |
| 9 | `content_hash` | 内容摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | 系统计算 | - | 内容摘要 |
| 10 | `last_synced_at` | 最近同步时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 最近同步时间 |
| 11 | `sync_status` | 同步状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 同步状态 |
| 12 | `error_code` | 错误码 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 错误码 |
| 13 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 14 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 15 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 16 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 17 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 18 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 91. 同步批次（`integration_sync_batch`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 同步批次 |
| 物理表名 | integration_sync_batch |
| 所属模块 | 飞书集成 |
| 业务用途 | 组织、员工、考勤等同步任务的批次、游标和对账结果 |
| 数据来源 | Celery/飞书 |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 5年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `tenant_id` | 飞书租户主键 | bigint | - | 是 | - | 否 | integration_feishu_tenant.id | 否 | 是 | 否 | ERP | - | 飞书租户主键 |
| 3 | `resource_type` | 资源类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | EMPLOYEE | 资源类型 |
| 4 | `sync_mode` | 同步模式 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | INCREMENTAL | 同步模式 |
| 5 | `idempotency_key` | 幂等键 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | - | 幂等键 |
| 6 | `cursor_before` | 起始游标 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 起始游标 |
| 7 | `cursor_after` | 结束游标 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 结束游标 |
| 8 | `status` | 批次状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 批次状态 |
| 9 | `started_at` | 开始时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 开始时间 |
| 10 | `finished_at` | 结束时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 结束时间 |
| 11 | `total_count` | 总记录数 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 总记录数 |
| 12 | `success_count` | 成功数 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 成功数 |
| 13 | `failure_count` | 失败数 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | ERP | - | 失败数 |
| 14 | `response_hash` | 响应摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 响应摘要 |
| 15 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 16 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 17 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 18 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 19 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 20 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 92. 同步记录（`integration_sync_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 同步记录 |
| 物理表名 | integration_sync_record |
| 所属模块 | 飞书集成 |
| 业务用途 | 逐条记录组织/员工/考勤同步结果和目标对象 |
| 数据来源 | 飞书 |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 5年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `batch_id` | 同步批次主键 | bigint | - | 是 | - | 否 | integration_sync_batch.id | UK1 | 是 | 否 | ERP | - | 同步批次主键 |
| 3 | `source_object_type` | 来源对象类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 来源对象类型 |
| 4 | `source_object_id` | 来源对象标识 | varchar | 128 | 是 | - | 否 | - | UK1 | 是 | 否 | 飞书 | - | 来源对象标识 |
| 5 | `target_object_type` | 本地对象类型 | varchar | 30 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 本地对象类型 |
| 6 | `target_object_id` | 本地对象主键 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 跨领域多态引用，服务层校验 |
| 7 | `content_hash` | 来源内容摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 来源内容摘要 |
| 8 | `status` | 同步状态 | varchar | 30 | 是 | PENDING | 否 | - | 否 | 是 | 否 | ERP | - | 同步状态 |
| 9 | `operation` | 执行动作 | varchar | 30 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | UPSERT | 执行动作 |
| 10 | `raw_response` | 原始响应 | jsonb | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 仅审计/问题排查 |
| 11 | `processed_at` | 处理时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 处理时间 |
| 12 | `created_by` | 创建人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 创建人主键 |
| 13 | `created_at` | 创建时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 创建时间 |
| 14 | `updated_by` | 更新人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | 会话主体 | - | 更新人主键 |
| 15 | `updated_at` | 更新时间 | timestamptz | - | 是 | now() | 否 | - | 否 | 是 | 否 | 系统生成 | - | 更新时间 |
| 16 | `is_deleted` | 逻辑删除标记 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | 系统生成 | - | 核心业务表默认逻辑删除 |
| 17 | `version` | 乐观锁版本 | integer | - | 是 | 0 | 否 | - | 否 | 否 | 否 | 系统生成 | - | 更新时version=version+1 |

## 93. 同步失败记录（`integration_sync_failure`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 同步失败记录 |
| 物理表名 | integration_sync_failure |
| 所属模块 | 飞书集成 |
| 业务用途 | 隔离无法匹配、数据冲突和调用失败的记录 |
| 数据来源 | ERP |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 5年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `batch_id` | 同步批次主键 | bigint | - | 是 | - | 否 | integration_sync_batch.id | 否 | 是 | 否 | ERP | - | 同步批次主键 |
| 3 | `sync_record_id` | 同步记录主键 | bigint | - | 否 | - | 否 | integration_sync_record.id | 否 | 是 | 否 | ERP | - | 同步记录主键 |
| 4 | `error_code` | 错误码 | varchar | 100 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 错误码 |
| 5 | `error_category` | 错误分类 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 错误分类 |
| 6 | `error_summary` | 脱敏错误摘要 | varchar | 1000 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 脱敏错误摘要 |
| 7 | `is_retryable` | 是否可重试 | boolean | - | 是 | false | 否 | - | 否 | 是 | 否 | ERP | - | 是否可重试 |
| 8 | `payload_hash` | 失败载荷摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 失败载荷摘要 |
| 9 | `occurred_at` | 发生时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发生时间 |

## 94. 同步重试记录（`integration_retry_record`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 同步重试记录 |
| 物理表名 | integration_retry_record |
| 所属模块 | 飞书集成 |
| 业务用途 | 每次有限重试的计划、结果和错误摘要 |
| 数据来源 | ERP |
| 主数据归属 | 飞书集成 |
| 数据保留期限 | 5年 |
| 敏感等级 | L2内部 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `failure_id` | 同步失败主键 | bigint | - | 是 | - | 否 | integration_sync_failure.id | UK1 | 是 | 否 | ERP | - | 同步失败主键 |
| 3 | `attempt_no` | 重试序号 | integer | - | 是 | - | 否 | - | UK1 | 否 | 否 | ERP | - | 重试序号 |
| 4 | `idempotency_key` | 重试幂等键 | varchar | 128 | 是 | - | 否 | - | UK2 | 是 | 否 | ERP | - | 重试幂等键 |
| 5 | `scheduled_at` | 计划重试时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 计划重试时间 |
| 6 | `started_at` | 开始时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 开始时间 |
| 7 | `finished_at` | 完成时间 | timestamptz | - | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 完成时间 |
| 8 | `status` | 重试状态 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 重试状态 |
| 9 | `error_summary` | 脱敏错误摘要 | varchar | 1000 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 脱敏错误摘要 |

## 95. 操作日志（`audit_operation_log`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 操作日志 |
| 物理表名 | audit_operation_log |
| 所属模块 | 审计 |
| 业务用途 | 记录用户/Agent/API对业务对象的操作结果 |
| 数据来源 | ERP |
| 主数据归属 | 审计 |
| 数据保留期限 | 至少5年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `request_id` | 请求追踪标识 | uuid | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 请求追踪标识 |
| 3 | `actor_type` | 执行主体类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 执行主体类型 |
| 4 | `actor_user_id` | 用户主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 用户主键 |
| 5 | `action` | 操作编码 | varchar | 128 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 操作编码 |
| 6 | `business_type` | 业务对象类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务对象类型 |
| 7 | `business_id` | 业务对象主键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 业务对象主键 |
| 8 | `result` | 操作结果 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 操作结果 |
| 9 | `risk_level` | 风险等级 | varchar | 20 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 风险等级 |
| 10 | `ip_address` | IP地址 | inet | - | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | IP地址 |
| 11 | `user_agent_hash` | 终端摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 终端摘要 |
| 12 | `occurred_at` | 发生时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发生时间 |
| 13 | `error_code` | 稳定错误码 | varchar | 100 | 否 | - | 否 | - | 否 | 否 | 否 | ERP | - | 稳定错误码 |

## 96. 数据变更日志（`audit_data_change_log`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 数据变更日志 |
| 物理表名 | audit_data_change_log |
| 所属模块 | 审计 |
| 业务用途 | 保存关键表字段修改前后值或脱敏摘要 |
| 数据来源 | ERP |
| 主数据归属 | 审计 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `operation_log_id` | 操作日志主键 | bigint | - | 否 | - | 否 | audit_operation_log.id | 否 | 是 | 否 | ERP | - | 操作日志主键 |
| 3 | `table_name` | 物理表名 | varchar | 128 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 物理表名 |
| 4 | `record_id` | 记录主键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 记录主键 |
| 5 | `field_name` | 字段名 | varchar | 128 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 字段名 |
| 6 | `before_value` | 修改前值或摘要 | text | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 修改前值或摘要 |
| 7 | `after_value` | 修改后值或摘要 | text | - | 否 | - | 否 | - | 否 | 否 | L4严格 | ERP | - | 修改后值或摘要 |
| 8 | `value_mode` | 记录模式 | varchar | 20 | 是 | MASKED | 否 | - | 否 | 否 | 否 | ERP | - | PLAIN/MASKED/HASH；敏感字段禁止PLAIN |
| 9 | `changed_by` | 变更人主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 变更人主键 |
| 10 | `changed_at` | 变更时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 变更时间 |

## 97. 登录日志（`audit_login_log`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 登录日志 |
| 物理表名 | audit_login_log |
| 所属模块 | 审计 |
| 业务用途 | SSO登录、失败、登出和会话失效审计 |
| 数据来源 | ERP |
| 主数据归属 | 审计 |
| 数据保留期限 | 5年 |
| 敏感等级 | L3敏感 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_id` | 用户主键 | bigint | - | 否 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 用户主键 |
| 3 | `tenant_key` | 飞书租户标识 | varchar | 64 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 飞书租户标识 |
| 4 | `open_id_hash` | 飞书开放标识摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 飞书开放标识摘要 |
| 5 | `login_type` | 登录类型 | varchar | 30 | 是 | FEISHU_SSO | 否 | - | 否 | 否 | 否 | ERP | - | 登录类型 |
| 6 | `result` | 登录结果 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 登录结果 |
| 7 | `ip_address` | IP地址 | inet | - | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | IP地址 |
| 8 | `user_agent_hash` | 终端摘要 | char | 64 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 终端摘要 |
| 9 | `occurred_at` | 发生时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 发生时间 |
| 10 | `failure_code` | 失败码 | varchar | 100 | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 失败码 |

## 98. 导出日志（`audit_export_log`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 导出日志 |
| 物理表名 | audit_export_log |
| 所属模块 | 审计 |
| 业务用途 | 记录敏感数据导出人、用途、范围和文件 |
| 数据来源 | ERP |
| 主数据归属 | 审计 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_id` | 导出人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 导出人主键 |
| 3 | `export_type` | 导出类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 导出类型 |
| 4 | `purpose` | 导出用途 | varchar | 500 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 导出用途 |
| 5 | `scope_summary` | 导出范围摘要 | varchar | 1000 | 是 | - | 否 | - | 否 | 否 | L3 | ERP | - | 导出范围摘要 |
| 6 | `filter_hash` | 筛选条件摘要 | char | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 筛选条件摘要 |
| 7 | `row_count` | 导出行数 | integer | - | 是 | - | 否 | - | 否 | 否 | 否 | ERP | - | 导出行数 |
| 8 | `file_object_id` | 导出文件主键 | bigint | - | 否 | - | 否 | file_object.id | 否 | 是 | 否 | ERP | - | 导出文件主键 |
| 9 | `approval_instance_id` | 审批实例主键 | bigint | - | 否 | - | 否 | approval_instance.id | 否 | 是 | 否 | ERP | - | 审批实例主键 |
| 10 | `exported_at` | 导出时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 导出时间 |
| 11 | `expires_at` | 文件失效时间 | timestamptz | - | 否 | - | 否 | - | 否 | 是 | 否 | ERP | - | 文件失效时间 |

## 99. 敏感数据访问日志（`audit_sensitive_access_log`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 敏感数据访问日志 |
| 物理表名 | audit_sensitive_access_log |
| 所属模块 | 审计 |
| 业务用途 | 记录查看工资、证件、银行卡等敏感数据的行为 |
| 数据来源 | ERP |
| 主数据归属 | 审计 |
| 数据保留期限 | 永久 |
| 敏感等级 | L4严格 |
| 现状 | 本次新增 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_id` | 访问人主键 | bigint | - | 是 | - | 否 | iam_user.id | 否 | 是 | 否 | ERP | - | 访问人主键 |
| 3 | `permission_code` | 使用权限编码 | varchar | 128 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 使用权限编码 |
| 4 | `business_type` | 对象类型 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 对象类型 |
| 5 | `business_id` | 对象主键 | varchar | 64 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 对象主键 |
| 6 | `field_group` | 敏感字段组 | varchar | 50 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 敏感字段组 |
| 7 | `access_type` | 访问类型 | varchar | 30 | 是 | - | 否 | - | 否 | 是 | 否 | ERP | VIEW_UNMASKED | 访问类型 |
| 8 | `purpose` | 访问用途 | varchar | 500 | 否 | - | 否 | - | 否 | 否 | L3 | ERP | - | 访问用途 |
| 9 | `request_id` | 请求追踪标识 | uuid | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 请求追踪标识 |
| 10 | `occurred_at` | 访问时间 | timestamptz | - | 是 | - | 否 | - | 否 | 是 | 否 | ERP | - | 访问时间 |

## 100. Django内容类型（`django_content_type`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | Django内容类型 |
| 物理表名 | django_content_type |
| 所属模块 | 身份权限 |
| 业务用途 | Django权限关联的应用与模型目录，由contenttypes框架维护 |
| 数据来源 | Django contenttypes |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码依赖已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `app_label` | 应用标签 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | project | 应用标签 |
| 3 | `model` | 模型名称 | varchar | 100 | 是 | - | 否 | - | UK1 | 是 | 否 | ERP | project | 模型名称 |

## 101. 用户直接权限（`iam_user_user_permissions`）

| 项目 | 内容 |
| --- | --- |
| 中文名称 | 用户直接权限 |
| 物理表名 | iam_user_user_permissions |
| 所属模块 | 身份权限 |
| 业务用途 | Django AbstractUser自动生成的用户与权限多对多表；业务授权优先使用角色，直接授权仅限受控例外 |
| 数据来源 | Django auth |
| 主数据归属 | 身份权限 |
| 数据保留期限 | 业务存续期+10年 |
| 敏感等级 | L2内部 |
| 现状 | 代码已存在 |

| 序号 | 字段名 | 中文名称 | 数据类型 | 长度/精度 | 必填 | 默认值 | PK | FK | 唯一 | 索引 | 敏感 | 数据来源 | 示例值 | 业务说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `id` | 主键 | bigint | - | 是 | - | 是 | - | PK | 是 | 否 | 系统生成 | - | UUID域使用UUIDv7；新业务表使用Django BigAutoField |
| 2 | `user_id` | ERP登录主体主键 | bigint | - | 是 | - | 否 | iam_user.id | UK1 | 是 | 否 | ERP | - | ERP登录主体主键 |
| 3 | `permission_id` | 权限主键 | bigint | - | 是 | - | 否 | auth_permission.id | UK1 | 是 | 否 | ERP | - | 权限主键 |

## 当前实现补充：组织与飞书同步

上文 101 表为目标设计，并非全部已建库。以下以本仓库 Django Migration 为准，不把规划中的 `organization_department` 等表误认为当前物理表。

| 物理表 | 模块 | 当前关键字段 | 约束与用途 |
| --- | --- | --- | --- |
| `organization` | `organization` | `organization_id`, `organization_code`, `organization_name`, `organization_type`, `parent_id`, `status` | 公司/部门树；稳定内部主键、编码唯一、父级无环 |
| `organization_position` | `organization` | `position_id`, `position_code`, `position_name`, `organization_id`, `legacy_organization_id`, `status` | `organization_id` 当前指向公司根节点；原职位主键和 HR 外键保留 |
| `organization_external_map` | `integration` | `app_id`, `tenant_key`, `kind`, `company_id`, `external_id`, `internal_id`, `last_pushed` | 外部 ID 唯一映射；职位映射按公司区分，`last_pushed` 为冲突检测基线 |
| `organization_sync_batch` | `integration` | `direction`, `status`, `preview_version`, `snapshot_hash`, `snapshot`, `company_roots`, `counts`, `conflicts` | 首次导入、回写和对账批次；`snapshot` 含员工基础信息，应按敏感数据控制访问和保留 |
| `organization_sync_item` | `integration` | `batch_id`, `kind`, `internal_id`, `external_id`, `status`, `before`, `after`, `attempt_count`, `error_code` | 每条同步结果与幂等恢复依据；不保存 Token/密码 |
| `organization_sync_config` | `integration` | `app_id`, `tenant_key`, `mode`, `company_roots`, `cutover_at` | 单应用/租户唯一切换配置；`ERP` 模式后方可回写 |

实际定义见 `organization/0002_company_positions_and_permission.py` 和 `integration/0003_organization_sync.py` 至 `0005_organization_sync_config.py`；权限由 `organization.manage_organization` 控制，完整组织数据范围仍待实现。
