# 项目详情显示需求 ID

项目详情“基本信息”第一行展示来源需求的业务编号 `requirement_code`，与需求列表中的“需求 ID”一致。保留内部 `requirement_id` 用于关联和既有导航，不将内部主键替代业务编号。没有关联需求的子项目返回 null，页面显示短横线。

项目详情及列表的既有 ProjectOut 增加可空字段；复用已加载的需求关系，不新增需求详情请求或扩大需求读取权限。无模型或 Migration 变更。OpenAPI 快照和生成客户端同步更新。

## 2026-10-19 发布

- 后端镜像 `mmos-public-backend:20261019-project-requirement-id`，在 `20261019-project-group-status` 上仅覆盖 schemas.py 和 use_cases/access.py。
- 构建文件 `deploy/compose/Dockerfile.project-requirement-id`；明确构建上下文见文件首行。
- 公网前端 release `/var/www/mmos-public/releases/20261019-project-requirement-id`。源快照保留上一版的项目群及 PMO 子项目功能，只增加基本信息字段和生成客户端；未发布工作区其他页面改动。
- 本地 8080 后端已重启；不改变业务 worker 或 HR 进程。
- 94 项相关后端测试、26 项前端测试通过；Ruff、ESLint、TypeScript、Django check、迁移漂移、契约检查及生产构建通过。
- 实际业务库只读核对 `C0004202610190001`，返回需求业务编号 `REQ-00000043`，ProjectOut 校验通过；公网、8080 和局域网 readiness 均为 200。

回退应用镜像到 `mmos-public-backend:20261019-project-group-status`，前端 current 切回 `/var/www/mmos-public/releases/20261019-project-group-status`。本次没有业务数据写入，不需要恢复数据库。
