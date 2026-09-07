# ADR-0002：使用火山引擎 TOS 存储业务文件

- 状态：Accepted
- 日期：2026-09-02

## Context

ERP 需要保存合同、简历、附件和工资单等业务文件。文件供应商现已确定为火山引擎 TOS；这些文件可能包含个人信息和财务信息，不能默认公开访问。

## Decision

- ERP 使用火山引擎官方 Python SDK，通过 `modules.integration.storage.TOSStorage` 适配 Django Storage。
- 业务模型与服务只使用 Django `default_storage`，不得直接依赖 TOS SDK。
- 生产使用私有 Bucket；默认通过有效期可配置的预签名 URL 读取，不保存永久公开 URL。
- 对象统一放在 `TOS_KEY_PREFIX` 下；数据库仅保存对象名和业务元数据，不保存访问密钥。
- 本地开发可保持 `TOS_ENABLED=false`，由 Django 文件系统存储兜底。生产必须显式启用并提供完整 TOS 配置。
- Django 静态资源仍由 Nginx 提供，不与业务附件混用。

## Consequences

- 项目不再需要 boto3 与 django-storages 的 S3 后端，减少一层协议兼容假设。
- 应用需要维护一个较小的 Django Storage 适配器，并用单元测试覆盖上传、下载、删除、HEAD 和签名 URL。
- Bucket 区域、Endpoint、跨域策略、生命周期、版本控制、服务端加密、备份和最小权限策略必须在上线前确认。
- 对象 Key 只表示存储位置；需要去重或导入幂等时，业务数据还必须记录内容哈希和来源标识。
