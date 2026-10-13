# 本地审批长连接仅观察启用记录

## 本批授权与步骤

用户已确认：验证通过后合入本地 main，备份并恢复演练原库，新增迁移，启用仅观察长连接，并按需配置飞书事件订阅。不修改人员、不撤权、不启用审批业务处理或 ERP → 飞书写回；本批不包含远端推送。

1. 在现有隔离分支同步最新主线，完整后端回归及静态检查；保留主目录原有前端未提交修改。
2. 原库只读一致快照备份到仓库外私有 ACL 目录，在本次新建 PostgreSQL 18 恢复，核对表内容、结构、约束、索引和序列指纹。
3. 恢复库执行完整迁移图，确认唯一新增迁移为 integration 0016；旧业务列及历史记录保留，不触发外部调用。
4. 验证通过后在隔离分支提交本批文件并预先构建镜像；短暂停止 ERP/Worker/Beat，取得当前一致备份并升级原库，再合入本地 main、同步依赖并启动新版本。主目录有源代码热加载挂载，不能在停机前合入新模型而让旧库缺列。不得 fake、不清库、不改历史迁移。
5. 私有 .env 仅启用 WebSocket 观察开关；审批处理和飞书写回继续关闭。只读预检、启动监听器，恢复原服务并检查 8080/4175 健康。
6. 核对当前 ERP 应用事件配置与审批定义订阅。只能以真实通道在线及 OBSERVED 回执分别证明连接/接收；不擅自发起或通过正式审批制造事件。

## 只读现状

- 源库：本机 127.0.0.1:5432 / enterprise_erp，PostgreSQL 18；主线迁移已齐全。
- 应用：cli_aaf81107c6389bcf，唯一允许租户；同步配置 1、公司 29、配置版本 4，read_enabled=true，authority_mode=INITIALIZING，approval_enabled=false。
- FEISHU_APPROVAL_PROCESSING_ENABLED=false；既有目录导入、账号开关保持原值，不改变数据权威。
- 隔离分支已快进至主线 55b242d 后叠加本批工作区改动，未覆盖主目录前端草稿。

## 实际结果

下述结果按实际执行填写，不以计划代替执行。

- 全量后端：同步最新 main 后，使用全新隔离测试库执行 `uv run pytest --reuse-db --create-db -o addopts='' -q`，2555 项通过、1 项跳过、2 项 SDK 上游弃用警告，1324.27 秒；没有关闭检查或删除测试。
- 静态/漂移检查：Ruff check/format、Django check、makemigrations 漂移及加载原 .env 的 Compose profile config 均通过；发布镜像 mmos-feishu-ws-release:20261013 已构建成功。
- 一致备份及恢复：已成功。仓库外 ACL 私有目录保留一致备份；137 张表及全部序列、结构、约束、索引在独立 PG18 恢复后指纹匹配。恢复库只新增 integration 0016，原业务列、历史迁移和旧约束索引均保留，监听器只读预检通过；原库未改动。
- 本地提交合并：3c7b393 已本地快进合入 main；主目录前端与 E2E 原有未提交修改未覆盖、未纳入本批。远端未推送。合并后使用隔离测试库再跑审批、SSO、同步、组织、模型归属与边界组合：715 项通过、2 项 SDK 上游警告，230.85 秒。
- 原库升级：已完成 integration 0016。停机后再次一致备份、独立恢复升级预检通过后才升级原库；137 张表的原业务列、历史记录与旧约束/索引保留，只有新增迁移记录与 transport 列/约束。备份及截图保留仓库外私有 ACL 目录，不提交。
- 真实长连接：监听器真实输出 feishu_ws_connected，容器正常运行；FEISHU_APPROVAL_WEBSOCKET_ENABLED=true、FEISHU_APPROVAL_PROCESSING_ENABLED=false。ERP/Worker/Beat 已恢复，8080 与实际 LAN 4175 的 live/ready 均 200；Nginx/Django 审批 POST 均 503。
- 飞书事件订阅：approval_instance 已添加，应用 1.0.8 已发布。首次定义订阅 API 返回 99991672；用户明确选择永久保留 approval:definition 后开通该应用身份权限并发布。转正、岗位变动、离职三项定义 subscribe API 均返回 code=0。没有修改任何审批定义或实例，其他已有事件和可见范围没有操作。
- 真实事件 OBSERVED 回执：未获得。

本记录不保存备份正文、飞书 Token、身份明细或私有凭证。详细步骤见 [长连接手册](feishu-approval-websocket.md)。

## 仍需验收

- 尚无真实审批事件回执；下一条获授权的真实审批状态变化需验证最小摘要与 OBSERVED 留存、重复消重及无 HR/权限变化。不能以通道在线或 subscribe 成功代替接收验收。
- 同步配置仍为 INITIALIZING、版本 4，approval_enabled=false；本批没有目录导入或数据权威切换。后续正式业务处理需独立规划与确认，不能自动释放观察记录。
- SDK 进程与 Django 热加载是独立的，改 SDK 代码须重启监听器。当前前端绑定 192.168.90.10:4175，localhost 不在本轮改变范围。
- approval:definition 是具有定义增删改能力的飞书权限，不是纯只读；按用户明确要求永久保留。ERP 运行代码只接收事件，不因此获得修改定义/实例或员工的业务授权。
