# 项目 Worker / Beat 与提醒观察容器

`deploy/project-jobs/compose.yaml`管理 Worker、Beat 和独立提醒观察容器，不创建数据库、Redis、前端或后端，不执行迁移。适用于已有ERP服务的项目/出勤任务迁移。它不是现有部署的自动替换命令；提交这些文件不会重建运行容器。

## 配置边界

- 固定已验证代码构建镜像：`docker build -t <approved-tag> apps/erp-server`，记录镜像ID；正式部署优先使用不可变摘要，禁止混入未提交源码。
- 复制`deploy/project-jobs/.env.example`到仓库之外，填写全部必需项。`PROJECT_JOBS_APP_ENV_FILE`是原应用配置的私有dotenv文件，保留业务开关和密钥；不要复制进Git或镜像。注意dotenv中的引号和美元符号转义，启动前用摘要比对验证，不输出完整环境。
- 私有应用dotenv必须显式提供与Web后端一致的`FEISHU_ALLOWED_TENANT_KEYS`（逗号分隔的已批准租户）和`FEISHU_CLIENT_ID`（登录应用ID）。只配置项目/财务应用凭据不够：前者决定有效人员身份，后者决定IAM身份查询的应用命名空间。不要新增租户、扩大角色或用项目/财务应用ID替换登录应用ID；只读IAM检查不要求登录应用Secret。两个变量保留在`env_file`中，不添加空的Compose `environment`覆盖。仅在部署参数文件中设置它们不会传入容器。
- `PROJECT_JOBS_SETTINGS_DIR`只放已批准的设置模块及其依赖（不包含env、日志或调度备份），模块通过`PROJECT_JOBS_SETTINGS_MODULE`加载；保持原有定时任务白名单、`CELERY_TASK_ROUTES`、`CELERY_TASK_DEFAULT_QUEUE`、时区和各项业务开关。不得直接启用未经确认的全局默认Beat任务。
- `PROJECT_JOBS_QUEUES`显式列出项目和出勤队列，不消费人事专用队列；节点名在`PROJECT_JOBS_WORKER_NODE`中指定。节点名、健康检查目的地必须一致。
- 数据库与Redis地址用现有Docker网络中的DNS名及内部端口，不能沿用容器自身的127.0.0.1。Redis缓存、Broker、结果库索引必须与现有服务相同。
- `PROJECT_JOBS_MEDIA_DIR`与后端共享实际媒体目录（设置模块的MEDIA_ROOT须为`/app/media`）；`PROJECT_JOBS_STATE_DIR`存放Beat持久化文件。目录预先建立并核实非root UID65534可访问，不自动创建错误目录。
- 无新端口、非root、只读根文件系统、限制日志大小；`unless-stopped`只保证Docker引擎运行后的自动恢复，不保证主机未启动Docker时运行。

## 启动前核对

Linux或手动Compose操作：

```sh
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml config --quiet
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml run --rm --no-deps project-worker python /ops/runtime_checks.py check-identity
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml run --rm --no-deps project-worker python manage.py check
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml run --rm --no-deps project-worker python manage.py migrate --check
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml run --rm --no-deps project-worker python /ops/runtime_checks.py check
```

上面的临时容器仅运行指定检查，不启动消费者或调度。把`runtime_checks.py check`分别在旧环境和容器中运行，对比代码 revision、配置 version、队列、调度和时区，并单独确认数据库身份。检查不再发布密钥摘要；版本一致不能代替逐项核对调度。不要运行会输出密钥的完整`compose config`。

在Web后端的实际运行环境中用同一份工具执行`python runtime_checks.py check-identity`，与容器比较`allowed_tenant_count`、`allowed_tenant_fingerprint`和`iam_configuration_fingerprint`。摘要按去重排序后的租户集合生成，IAM摘要还包括登录应用ID；工具不输出租户键、应用ID或Token，也不连接数据库或发送飞书请求。非空但错误的配置需要通过两边摘要一致性识别，单边启动检查不能自动证明它与Web相同。自定义设置模块必须读取上述变量，不能以空常量覆盖；检查以Django最终生效的值为准。

两个服务的Compose命令均使用同一条`runtime_checks.py run`监督路径；它先检查以上两项IAM有效配置，再执行项目应用、任务路由与基础设施预检，最后启动Celery并维护就绪心跳。缺失、空值或无效结构会退出，消费者/调度器不会启动；不会额外嵌套另一个启动器。该路径覆盖新建容器、直接Compose启动和Docker自动重启。已有旧容器必须先按下述切换流程用更新后的Compose重建，单纯`start`/`restart`不会更新旧容器的环境或命令。修正私有env后同样需要重建以应用新环境；不要覆盖服务命令绕过监督路径。显式`compose run ... python ...`仅用于上面的维护检查，不启动消费者。

Windows包装器：用一个私有、可信的PowerShell文件设置上述`$env:PROJECT_JOBS_*`变量，然后设置`$env:PROJECT_JOBS_ENV_SCRIPT`为该文件路径。包装器会执行该文件，因此不得指向下载或不可信脚本。它在up/start/restart/run时检查本机Celery与已有调度文件，并使用包含启动前身份配置检查的Compose模板；若正在做旧服务不停机的只读预检，可直接使用上面的Compose命令。Linux需人工检查旧进程，不依赖Windows检查器。

```powershell
$env:PROJECT_JOBS_ENV_SCRIPT = '<absolute trusted private config.ps1>'
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 config --quiet
```

包装器使用普通`$args`转发，不使用会吞掉Docker `-d`为PowerShell `-Debug`的高级参数；建议始终写完整`--detach`。

## 切换步骤

1. 停止旧Beat，确认不会被旧启动器自动拉起；确认旧Worker active/reserved为空，再温和关闭Worker，核对进程退出。不要直接停数据库、Redis或人事容器。
2. 复制停止后的原调度文件及WAL/SHM作为回滚副本。Python3.13的SQLite调度只读dbm会忽略WAL，不能仅复制主文件或以只读shelve判断记录丢失。
3. 使用完整SQLite快照迁移，只接受受信任的本机调度库，目标必须不存在：

```sh
python deploy/project-jobs/runtime_checks.py snapshot /private/old/celerybeat-schedule /private/new/celerybeat-schedule
python deploy/project-jobs/runtime_checks.py inspect /private/old/celerybeat-schedule --trusted-local-state
python deploy/project-jobs/runtime_checks.py inspect /private/new/celerybeat-schedule --trusted-local-state
```

`inspect`反序列化Celery pickle，只能用于自己控制的调度文件，禁止读取外部上传文件。比较每项last_run_at、total_run_count、任务名、时区，确认一致；其他dbm格式应单独设计导出方案，不能当作空调度继续。

4. 仅启动Worker并验证，随后启动唯一Beat：

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 up --detach project-worker
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 exec -T project-worker python /ops/runtime_checks.py probe --queue '<project-queue>' --queue '<attendance-queue>'
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 up --detach project-beat
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 up --detach project-reminder-monitor
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 ps
```

探针发送Celery内置accumulate任务，不写业务表，检查成功后清理结果记录。检查Worker pong、两队列往返、Beat分钟任务计数增长、定点任务未提前重置、应用健康与人事容器启动时间不变。一次只允许一套项目Beat，不能同时启动根compose.yaml的通用Beat。

## 回滚与本次记录

提醒观察容器必须使用包含提醒模型迁移和 `monitor_reminders` 命令的同一发布镜像；先完成数据库迁移再启动。回滚到没有提醒功能的版本前停止 `project-reminder-monitor`，避免旧镜像反复重启。

回滚先停止容器Beat、等待Worker空闲后停止Worker；从容器最新状态制作完整快照，备份旧文件并处理原WAL/SHM，再恢复原生入口。不要用迁移前旧时间直接覆盖，否则可能重放定时任务。

2026-10-28已完成一次运行迁移：基于86cf507和既有默认子表选择修补，11项调度、原两个队列与时区保持一致；分钟任务恢复，Worker pong和无业务副作用探针通过。运行配置、密钥和状态仍位于私有发布目录，未随本次入库。这里只保存可复用模板与检查工具，未自动切换现有服务到本模板。


## 共享项目应用配置与启动保护

Web、项目 Worker 与 Beat 显式设置 `FEISHU_PROJECT_APP_CONFIG_FILE` 指向同一份私有 JSON（容器模板为 `/runtime/project-settings.json`）。文件只允许三个非空字符串键：`FEISHU_PROJECT_APP_ID`、`FEISHU_PROJECT_APP_SECRET`、`version`。version 是人工发布版本（例如日期加递增编号），不能由密钥计算；轮换凭据时同步更新 version。不要将文件提交 Git 或输出内容。读取失败、重复键、多余字段或空值会直接阻止 Django 启动，不回退到环境变量。没有配置文件的开发环境仍支持显式项目应用环境变量，生产任务启动器要求文件和版本齐全。私有 settings 不应再次覆盖项目凭据。

新镜像必须将真实源码版本写入 `/app/REVISION`；未提交改动用提交号加源码摘要标识，不能标成干净提交。源码部署使用 Git HEAD 并标识 dirty；审计不接受 unknown 或 dirty。启动器先检查有效IAM租户名单及登录应用ID，然后检查项目凭据、数据库、Broker/Backend、共享 Django 缓存、产出执行任务注册和 `PROJECT_JOBS_QUEUES` 对实际路由的覆盖，再保留原参数启动 Celery。缺少必需项即非零退出。保持唯一 Beat 与原 `/state/celerybeat-schedule` 挂载，禁止重置调度历史。

监督进程每 30 秒向共享 Django cache 写 `project-jobs:heartbeat:worker` / `project-jobs:heartbeat:beat`，120 秒过期。仅包含 revision、config_version、credential_presence、node、queues、timestamp、ready；不含凭据或密钥摘要。心跳与 solo 执行任务独立，表示进程存活，不代表业务任务一定成功；进程退出后清理自身心跳。一个部署只能运行一个对应角色，使用不同缓存命名空间隔离不同部署。Web 与任务服务须使用相同 Django cache 地址、数据库编号和 KEY_PREFIX，Web 开启 `OUTPUT_RUNTIME_MONITORING_ENABLED=true` 后展示该信号。

只读审计（不会派发业务任务，默认不会请求源表）：

```sh
python deploy/project-jobs/runtime_checks.py manifest
python deploy/project-jobs/runtime_checks.py audit --expect-revision '<actual-source-revision>' --compare /private/web-manifest.json
python deploy/project-jobs/runtime_checks.py audit --token-check
python deploy/project-jobs/runtime_checks.py audit --source-url '<explicitly-authorized-source-url>'
```

`manifest` 必须分别在真实 Web/Worker/Beat 环境运行；保存其安全 JSON 后用 `--compare` 对比。`audit` 同时核对共享心跳与 Celery active_queues 的实际消费节点；忙碌 solo 节点可能无法及时响应 inspect，此时审计返回未通过，不能凭此断言业务失败。`--token-check` 仅申请项目应用 tenant token、不输出 token；`--source-url` 仅显式读取源表元数据/列结构（schema_only），不常规扫描全表，也不导入数据。返回非零时不要发布；诊断输出只保留异常类型以免泄漏 URL 或响应正文。`probe` 是另一个显式的队列往返操作，会派发无业务写入的 accumulate 任务。


### 就绪与发布边界

Worker 启动时先清除旧角色心跳，监督器给子进程传入本次唯一 nonce。只有 Celery `worker_ready` 信号回写相同 nonce、节点、源码 revision 和配置 version 后（最多等待 60 秒），监督器才发布 `ready=true` 心跳；启动失败或超时会终止子进程并返回非零。Compose healthcheck 因而不会在仅创建 Python 进程时放行 Beat。启动握手完成后的心跳是独立进程存活信号，不能保证 Broker 始终连接，也不替代审计的 active_queues 或任务业务结果。

本变更目前仅修改隔离分支代码和模板，未切换现有 Web、Worker 或 Beat。按当前 main 发布偏好，应先完成代码审查、验证并由用户确认提交/合并，再从 main 构建包含实际源码 revision 的镜像。部署前备份私有配置和 Beat 状态、统一共享 JSON/版本、确认旧 Worker 空闲；按本手册停止唯一旧 Beat 并切换，随后执行 manifest/队列审计。不要将未合并分支直接替换正在运行的服务。

## 独立提醒观察进程

`project-reminder-monitor` 每轮通过 `annotation.services.reconcile_reminders()` 更新持久化提醒，完成后等待 60 秒；它不启动 Celery，也不依赖 Worker 健康或 Beat 调度。服务层负责跨进程互斥和幂等，避免重复观察重叠写入。该进程不自动重试业务任务、不触发补同步，也不发送外部消息。

观察容器继承同一镜像、数据库、缓存和只读配置目录，但不经过 `runtime_checks.py run`。仅该容器清空 `FEISHU_PROJECT_APP_CONFIG_FILE/ID/SECRET`，并通过 `REMINDER_PROJECT_APP_CONFIG_FILE=/runtime/project-settings.json` 每轮检查被观察的配置文件。因此项目凭据缺失或 JSON 损坏不会在观察进程启动时阻断；Web/Worker/Beat 的严格启动保护保持原样。自定义 settings 不得重新覆盖这些观察容器变量。

数据库不可用时无法写入数据库提醒；命令输出固定安全事件 `reminder_monitor_reconcile_failed` 并等待下一轮重试，恢复后重新建立连接并继续扫描。Redis 不可用的观察由服务层转换为运行异常；若异常逸出也会安全重试。日志不包含原始异常文本、连接 URL 或凭据。SIGINT/SIGTERM 会结束等待，当前扫描完成后退出；默认 Docker 停止宽限为 120 秒。整个主机、数据库或观察容器离线仍需外部基础设施告警，不能把没有新提醒解释为系统健康。

单次验证（会更新提醒，不执行被提醒的业务动作）：

```sh
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml run --rm --no-deps project-reminder-monitor python manage.py monitor_reminders --once
docker compose --env-file /private/project-jobs.env -f deploy/project-jobs/compose.yaml logs --tail 50 project-reminder-monitor
```

`--once` 失败返回非零状态；常驻命令的 `--interval` 接受 10–3600 秒，默认 60 秒。独立启动观察容器可直接使用 `docker compose ... up --detach --no-deps project-reminder-monitor`；Windows 包装脚本的整体切换保护仍要求已有 Beat 状态，独立故障诊断时不应借此重启 Worker/Beat。

岗位成本提醒直接扫描最近 90 个北京时间自然日的当前有效产出明细，不要求已经保存经营周报。仅正数内部出勤需要岗位成本；零值、空出勤和外部人员不会产生岗位成本缺失提醒。岗位、公司身份及业务月份沿用 HR/薪资公开服务，明确为零的成本有效，未来月份成本不能覆盖过去月份。按项目/岗位/公司/月合并，未分配岗位的员工暂按人员身份区分；每轮分别限制发现事实和复核未解决提醒的条数。成本补齐或当前来源不再有对应出勤后解除提醒；超过 90 天的历史数据不由此实时扫描覆盖。

解除岗位成本提醒时复用人员分类规则，每个分组每轮最多核对 100 条事实并保存核对进度；完整扫描确认无内部出勤后才解除，大分组需要多轮。成本标准补齐后的解除不受该限制。
