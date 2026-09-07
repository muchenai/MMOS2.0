# OpenAPI

ERP API 由 Django Ninja 在 `/api/v1/openapi.json` 生成，Assistant使用同一份Django API和服务契约。执行`pnpm api-client:generate`会先把确定性快照写入`schema.json`，再生成`packages/api-client/src/generated/schema.d.ts`。

当前只提供系统与Assistant健康检查，业务契约会在字段和权限确认后增加；不要手写与Ninja Schema重复的DTO。
