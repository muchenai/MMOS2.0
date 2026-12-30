# OpenAPI

[Django Ninja 入口](../../apps/erp-server/src/erp_server/api.py) 挂载到 `/api/v1/`，运行时契约为 `/api/v1/openapi.json`。从根目录执行以下流程。

1. 【必须 MUST】API 路由、Schema 或 CLI 命令定义变化后运行 `pnpm api-client:generate`。检查 [OpenAPI 快照](schema.json)、[CLI 清单](../cli/manifest.json) 和 [TypeScript 类型](../../packages/api-client/src/generated/schema.d.ts) 的实际差异。获准提交时一并纳入相关变化。禁止手改生成物掩盖差异或重复定义 DTO。
2. 运行 `pnpm contracts:check`。[检查脚本](../../scripts/check-contracts.mjs) 比对当前产物并校验 CLI 元数据。兼容性另按 [后端契约规则](../../docs/standards/backend/development.md#3-接口契约与错误处理) 对照上个发布版本以及现有管理端、独立 CLI 等消费者。
3. 核对 [Django URL 配置](../../apps/erp-server/src/erp_server/urls.py)。直接挂载的健康检查、公开入职资料视图等不由 Ninja 生成。对实际入口补请求、授权与响应测试，不能因快照无变化就宣称未影响调用方。
