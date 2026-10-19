# MMOS 公网反向隧道（2026-10-16）

入口：https://mmos.muchenai.com/

## 拓扑

浏览器 → 124.174.100.164 Nginx HTTPS → 服务器 127.0.0.1:18081 → Windows 反向 SSH → 本机 127.0.0.1:8081 → mmos-public-backend Gunicorn → 已有 PostgreSQL/Redis。

前端使用正式构建，不公开 Vite 开发端口。数据库仍在办公电脑 Docker 中，电脑、网络及 Docker Desktop 必须持续运行。独立 production 后端禁用 DEBUG、启用安全 Cookie，信任来源仅为公网 HTTPS 域名。本地开发服务另行保留。

## 服务与文件

- 服务器 SSH：root@124.174.100.164:22，部署密钥为本机用户目录 .ssh/knowledge_agent_124_ed25519；不记录私钥内容。
- Nginx：/etc/nginx/sites-available/mmos.muchenai.com。
- 前端：/var/www/mmos-public/current → releases 内本次构建。
- Django 静态文件：/var/www/mmos-public/static。
- 旧 Nginx 备份：/var/backups/mmos-public/nginx-20261016120224.conf。
- 本机容器：mmos-public-backend，镜像 mmos-public-backend:20261019-application-start-date（含日期解析修复、立项提交重名校验和起始日期默认当天）。
- Compose：deploy/compose/compose.public-tunnel.yaml。
- 私有环境文件：.data/mmos-public/runtime.env（忽略提交，限制 ACL）。
- Windows 计划任务：MMOS-Public-Tunnel，以 SYSTEM 开机运行，断线 5 秒重试。
- 隧道脚本：.data/mmos-public/maintain-tunnel.ps1。
- 隧道密钥：本机用户 .ssh/mmos_public_tunnel_ed25519，ACL 仅 SYSTEM 和 Administrators。
- 隧道账号：mmos-tunnel，无交互 shell；sshd 和 authorized_keys 双层只允许远端 127.0.0.1:18081。
- 构建使用固定 Node 22.22.2，本机默认工具链可能是其他版本。

## 飞书登录

2026-10-16 已在当前登录应用「沐晨·司南项目小助手」（cli_aaf81107c6389bcf）的开发者后台「安全设置 → 重定向 URL」新增：
https://mmos.muchenai.com/api/v1/iam/feishu/callback

已保留全部原内网及 localhost 回调。复测 HTTP 302、公网回调参数及 Secure/HttpOnly Cookie 正常，20029 错误消失，进入程德超账号的飞书授权页。用户明确确认新增 user ID 及受雇信息授权后，已在浏览器完成授权及公网回调，以程德超账号进入工作台；刷新后登录保持，项目主库正常加载。首次停留的 OAuth 请求过期，重新从公网发起后成功，不复用旧 state。

## 检查与维护

    docker compose -f deploy/compose/compose.public-tunnel.yaml ps
    Get-ScheduledTask -TaskName MMOS-Public-Tunnel
    curl.exe https://mmos.muchenai.com/health/ready

容器使用 unless-stopped，隧道由计划任务恢复。电脑重启后需 Docker Desktop 启动。本次未新增重复 Celery worker/beat，异步业务服务不在本次验证范围。

更新镜像后通过 Compose 重建后端；模型变更先备份并完整迁移。前端每次构建上传到新 releases 目录后切换 current。

### 2026-10-19 产出日期修复发布

为避免顺带发布工作区内尚未上线的报价变更，本次只在原镜像上覆盖
`output_normalization.py`、`output_sync.py`。没有模型或接口契约变更。

    docker build -f deploy/compose/Dockerfile.output-date-fix -t mmos-public-backend:20261019-output-dates apps/erp-server/src/modules/annotation/use_cases
    docker compose -f deploy/compose/compose.public-tunnel.yaml up -d --no-deps backend

异步任务仍使用 `scratch/run-directory-worker.ps1` 启动的现有 Windows Celery worker。
部署时通过 Celery 控制命令对该节点执行温和关闭，等待当前任务结束后，在受管终端会话重新运行
同一启动脚本，保留其现有环境。只重建 Gunicorn 容器不会刷新该 worker 已加载的 Python 模块。
需核验 worker 重新上线、后台无活动的旧节点、来源日期落在请求范围且产出事实实际入库。
旧镜像 `mmos-public-backend:20261016` 保留供回退；回退也需恢复对应 worker 代码。

### 2026-10-19 立项提交重名校验发布

在日期修复镜像内对 `applications.py`、`subproject_reviews.py` 定点加入校验。
构建不复制当前工作区业务源码，避免后续合并的 PMO 等功能混入旧运行时；补丁锚点不符合预期时构建失败。
普通项目与子项目在提交审批前检查已有项目名称，沿用全局唯一、忽略首尾空白与英文大小写的规则。
冲突时返回 409，申请状态和版本不变，不新增审批任务；审核时仍复核以防审批期间发生同名竞争。
本次没有模型或接口契约变更，无需迁移或重启 Celery worker。

    docker build -f deploy/compose/Dockerfile.application-name-fix -t mmos-public-backend:20261019-application-names apps/erp-server/src/modules/annotation/use_cases
    docker compose -f deploy/compose/compose.public-tunnel.yaml up -d --no-deps backend

发布前备份数据库；回退时将 Compose 镜像恢复为 `mmos-public-backend:20261019-output-dates` 后重建后端。
本次相关回归测试 239 项通过，Ruff、Django 系统检查与迁移漂移检查通过。

### 2026-10-19 立项起始日期默认当天

新建普通立项草稿时，项目起始日期默认使用业务时区 `Asia/Shanghai` 的当天日期，
可在申请中修改；需求本身的资源开始日期不变。已有申请、幂等重试与子项目继承日期不受影响。
PM 自承接和 PMO 指定 PM 的工作区入口共用此初始化逻辑。

在现网重名校验镜像中只修改日期初始化，不复制工作区源码，不新增接口或模型变更。
发布前备份数据库，仅重建后端，无需迁移或重启 Celery worker。

    docker build -f deploy/compose/Dockerfile.application-start-date-fix -t mmos-public-backend:20261019-application-start-date apps/erp-server/src/modules/annotation/use_cases
    docker compose -f deploy/compose/compose.public-tunnel.yaml up -d --no-deps backend

回退时将 Compose 镜像恢复为 `mmos-public-backend:20261019-application-names` 后重建后端。
相关回归测试 278 项通过，含北京时间跨日与已有申请日期保留；Ruff、Django 系统检查及迁移漂移检查通过。

## 验证与限制

- 公网 DNS：124.174.100.164。
- HTTPS 首页、静态资源、未登录会话接口正常；浏览器无页面异常。
- readiness：database/cache 均 ok；迁移无待执行项。
- OAuth 跳转使用公网回调；白名单已配置；已完成真实用户授权、公网回调登录及刷新后会话保持验证。
- 隧道只监听服务器回环；模拟断线后自动恢复。
- 未授权远端端口 18082 被拒绝，ExitOnForwardFailure=255。
- 复用通配符证书，有效期至 2026-11-23，需按既有证书维护流程续期。
- OAuth 查询参数不进入 Nginx 访问日志；错误日志为 crit；Gunicorn 只记录不含查询参数的路径。
- 未启用的飞书审批回调入口继续返回 503。
