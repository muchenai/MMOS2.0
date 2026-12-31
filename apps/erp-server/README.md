# ERP Server

Django 5.2 LTS 模块化单体，是 ERP 业务规则、事务和数据的唯一权威源。

开发前查阅 [后端开发规范](../../docs/standards/backend/development.md)，按 [后端清单](../../docs/standards/backend/checklist.md) 验收。涉及模型或历史数据时，同时核对 [数据库开发](../../docs/standards/database/development.md) 和 [迁移与恢复](../../docs/standards/database/migration.md)。

## 约定

- HTTP：Django Ninja，统一挂载在 `/api/v1/`，OpenAPI 文档位于 `/api/v1/docs`。
- 登录：Django Session；飞书 OAuth 由 `modules.iam` 接入并映射到 ERP 用户。
- 异步：事务成功后通过 `transaction.on_commit` 投递 Celery；任务必须幂等。
- 数据库：所有环境统一使用 PostgreSQL 18 和 Django Migration。
- 文件：`modules.integration.storage.TOSStorage` 使用火山引擎官方 SDK 接入 TOS；模型和服务只依赖 Django `default_storage`。
- 受控文件：`/api/v1/integrations/files` 上传，按项目权限授权；下载始终经 Session 保护的附件响应，不公开存储 key 或 MEDIA URL。Pillow 解码 PNG/JPEG/WebP（2 MiB）；pypdf 解析 PDF，OOXML 包检查 DOCX/XLSX（20 MiB）。这不是恶意软件扫描，宏和加密文档严格拒绝，普通超链接允许。详见 ADR 0006。
- 模块之间的写操作调用对方服务层，不直接保存对方模型。
- Assistant：`modules.assistant`使用真实ERP用户上下文，只编排领域服务，不建立第二套数据访问层。

运行时模块限定为`iam`、`organization`、`hr`、`annotation`、`payroll`、`approval`、`integration`、`audit`和`assistant`。

业务字段未确认前，模块只保留结构与职责说明。`iam.User` 作为技术性自定义用户模型会在第一次迁移中建立，以避免上线后再切换 Django 用户模型。

已追加 IAM 技术授权、飞书绑定、一次性 OAuth 尝试和安全事件表。
使用 `python manage.py provision_sso_access --help` 查看可信运维开通命令。
飞书默认关闭，配置与联调见根目录 `docs/runbooks/feishu-sso.md`。

存活检查为`/health/live`，就绪检查为`/health/ready`；后者会实际检查 PostgreSQL 和 Redis。从仓库根目录执行`pnpm api-client:generate`可导出 OpenAPI 并重新生成 TypeScript Client。

产出文件用途 `OUTPUT` 仅支持 UTF-8 CSV 与 XLSX（20 MiB）。XLSX 使用锁定的 openpyxl 只读读取，不执行公式；仅使用文件中已缓存的公式结果，未计算的公式值保留为空。多个有内容的工作表必须显式指定名称；缺列只报告，不补零。宏、嵌入对象、外部工作簿关系和 CSV 公式载荷拒绝。
