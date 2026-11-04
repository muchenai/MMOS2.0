# 项目 Worker / Beat 独立容器

`deploy/project-jobs/compose.yaml`只管理两个任务容器，不创建数据库、Redis、前端或后端，不执行迁移。适用于已有ERP服务的项目/出勤任务迁移。它不是现有部署的自动替换命令；提交这些文件不会重建运行容器。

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

上面的临时容器仅运行指定检查，不启动消费者或调度。把`runtime_checks.py check`分别在旧环境和容器中运行，对比有效配置指纹、队列、调度和时区，确认数据库身份及飞书配置未变化。该指纹不能代替逐项核对调度。不要运行会输出密钥的完整`compose config`。

在Web后端的实际运行环境中用同一份工具执行`python runtime_checks.py check-identity`，与容器比较`allowed_tenant_count`、`allowed_tenant_fingerprint`和`iam_configuration_fingerprint`。摘要按去重排序后的租户集合生成，IAM摘要还包括登录应用ID；工具不输出租户键、应用ID或Token，也不连接数据库或发送飞书请求。非空但错误的配置需要通过两边摘要一致性识别，单边启动检查不能自动证明它与Web相同。自定义设置模块必须读取上述变量，不能以空常量覆盖；检查以Django最终生效的值为准。

两个服务共用Compose `entrypoint`，每次真正启动Celery前先检查以上两项有效配置；缺失、空值或无效结构会退出，消费者/调度器不会启动。该路径覆盖新建容器、直接Compose启动和Docker自动重启。已有旧容器必须先按下述切换流程用更新后的Compose重建，单纯`start`/`restart`不会更新旧容器的环境或entrypoint。修正私有env后同样需要重建以应用新环境；不要用`--entrypoint`绕过检查。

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
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File deploy/project-jobs/compose.ps1 ps
```

探针发送Celery内置accumulate任务，不写业务表，检查成功后清理结果记录。检查Worker pong、两队列往返、Beat分钟任务计数增长、定点任务未提前重置、应用健康与人事容器启动时间不变。一次只允许一套项目Beat，不能同时启动根compose.yaml的通用Beat。

## 回滚与本次记录

回滚先停止容器Beat、等待Worker空闲后停止Worker；从容器最新状态制作完整快照，备份旧文件并处理原WAL/SHM，再恢复原生入口。不要用迁移前旧时间直接覆盖，否则可能重放定时任务。

2026-10-28已完成一次运行迁移：基于86cf507和既有默认子表选择修补，11项调度、原两个队列与时区保持一致；分钟任务恢复，Worker pong和无业务副作用探针通过。运行配置、密钥和状态仍位于私有发布目录，未随本次入库。这里只保存可复用模板与检查工具，未自动切换现有服务到本模板。
