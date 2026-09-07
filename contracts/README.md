# Contracts

跨进程的版本化契约。Django Ninja 生成的 OpenAPI 是 HTTP 契约来源；提交快照用于评审、兼容性检查和 TypeScript Client 生成。事件契约只用于确有跨进程消费者的消息，不把 Django 内部调用事件化。
