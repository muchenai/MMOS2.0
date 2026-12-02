# 请求与 SQL 性能观测

默认关闭，不改变业务授权或数据，也不要求开启 Django DEBUG。

## 核验部署使用的中间件

在待发布实例的实际 settings 下执行 `python manage.py check --deploy --tag mmos_runtime`。显式设置 `MIDDLEWARE` 的运行配置会覆盖仓库默认列表。检查会报告请求内权限复用缺失、重复或顺序错误，也会报告启用查询观测却未加载观测中间件的情况。

如部署使用独立的 `backend.json`，可在受限的发布暂存目录准备配置副本：

```sh
python manage.py prepare_read_scope_config backend.json backend.staged.json
```

命令只向新文件写入副本，保留其他配置项，并使 `ReadRequestScopeMiddleware` 在 Django 身份认证中间件之后生效一次。用目标镜像加载暂存副本，再执行上述部署检查。副本包含原配置的敏感值，应使用与原文件相同的访问控制。正式替换和重新加载由发布流程执行。

## 启用

在经过授权的目标环境设置并重启后端：

```text
QUERY_OBSERVATION_ENABLED=true
QUERY_OBSERVATION_SAMPLE_RATE=0.01
QUERY_OBSERVATION_SLOW_MS=500
```

先按采样率选择请求，再对选中的请求采集；仅耗时达到阈值的采样请求输出一条 `erp_server.query_observation` INFO JSON。采样为 0 时不采集；1 为全采集。阈值 0 输出所有被采样请求。未被采样的慢请求不会被事后补采，不能用这些日志计算全量 p95 或总请求数。默认 1%/500ms 只是初始诊断配置，部署后评估开销和日志留存再调整。本次代码实现不代表已在服务器开启。

记录 developer-defined `route` 名称、有限 HTTP method、status、request_ms、sql_count、sql_errors、sql_ms、sql_max_ms、slowest_query_fingerprint、measurement_scope。不记录 URL 路径及参数、请求头、cookie、session、身份、响应正文、SQL 文本、SQL 参数、数据库返回值或异常消息。未匹配的路由统一记为 unresolved。

最长 SQL 指纹是以 SECRET_KEY 为密钥、对传给数据库的 SQL 模板计算的 HMAC-SHA256，不读取绑定参数。它用于同环境定位重复查询形状，不可还原 SQL；SQL 中手写字面值改变或 SECRET_KEY 轮换都会改变指纹。日志系统不得记录密钥。不存在生产 SQL 文本查询映射表，需在隔离环境结合源码复现。

## 解释范围

- sql_ms 是本请求同步数据库 execute/executemany 的累计时间，sql_max_ms 是其中最大值；不等于完整数据库取数、Python 序列化或网络时间。
- executemany 计一次驱动调用；其他线程、Celery任务、外部 HTTP 不纳入SQL统计。
- 支持 Django 在同步线程中执行的 middleware/ORM；不宣称覆盖外部线程自行执行的 SQL。
- streaming 响应只测到响应对象返回，标记 response_start，不消费或包裹迭代器，因此后续迭代中的 SQL/流传输不计入。
- 请求级变量隔离，不保存跨请求权限上下文。观察器不申请业务锁、不连接缓存、不写数据库。
- logger 输出失败不会改变业务返回；SQL和业务异常按原行为传播，不记录异常内容。

## 排查与回退

先按 route 比较 SQL 数、累计和最长耗时，区分 N+1、单 SQL 慢、Python/网络/锁等待。高 SQL 数但累计低与少数 SQL 极慢需要不同优化。进一步执行计划验证应在脱敏、隔离数据中使用有界只读查询；不得将用户输入写入日志。

关闭 `QUERY_OBSERVATION_ENABLED` 并重启可立即回退。无需数据库迁移。启用 pg_stat_statements、数据库慢日志或生产 EXPLAIN 属于单独运维变更，本功能不会自动执行。
