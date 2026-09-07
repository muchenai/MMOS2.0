# TOS 文件存储

## 配置

生产环境设置以下变量并令 `TOS_ENABLED=true`：

```dotenv
TOS_ENABLED=true
TOS_ENDPOINT=tos-cn-beijing.volces.com
TOS_REGION=cn-beijing
TOS_BUCKET_NAME=replace-me
TOS_ACCESS_KEY=replace-me
TOS_SECRET_KEY=replace-me
TOS_SECURITY_TOKEN=
TOS_KEY_PREFIX=enterprise-erp
TOS_CUSTOM_DOMAIN=
TOS_SIGNED_URL_EXPIRE_SECONDS=3600
```

Endpoint 和 Region 必须与 Bucket 所在区域一致。`TOS_CUSTOM_DOMAIN` 仅在已配置可信自定义域名时填写；留空时系统生成短期预签名 URL。临时安全凭证可通过 `TOS_SECURITY_TOKEN` 传入。

## 上线检查

1. 使用私有 Bucket，禁止匿名读写，应用凭据只授予目标 Bucket 和前缀所需的最小权限。
2. 凭据放入服务器秘密管理设施或受限环境文件，不进入 Git、日志、数据库和前端构建产物。
3. 核对 CORS、服务端加密、版本控制、生命周期、跨区域备份和费用告警策略。
4. 用测试文件执行上传、下载、签名 URL、删除和不存在对象检查；同时验证非授权用户不能访问。
5. 下载或导出任务必须检查响应状态、错误码、`Content-Type`、文件头和预期大小，不能把错误 JSON 当作业务文件入库。

## 故障处理

- 配置缺失：Django 启动会报告缺少的 `TOS_*` 变量。
- 对象不存在：确认数据库对象名、`TOS_KEY_PREFIX` 和 Bucket 是否一致。
- 签名失效：检查服务器时钟、Endpoint/Region 和签名有效期；不要改成永久公开 URL 规避。
- 权限失败：核对应用身份、临时凭证是否过期和目标前缀权限，禁止临时扩大为全 Bucket 公共权限。
