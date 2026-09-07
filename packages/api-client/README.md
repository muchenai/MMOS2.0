# API Client

由`contracts/openapi/schema.json`生成的 TypeScript API Client。`src/generated/schema.d.ts`只能通过`pnpm api-client:generate`更新；`src/index.ts`提供带 Django Session Cookie 的类型化客户端工厂。

前端通过`@enterprise-erp/api-client`工作区依赖引用，不复制服务端 DTO。
