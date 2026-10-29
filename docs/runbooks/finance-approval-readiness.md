# 财务审批初始化、启动与测试交接

适用范围：MMOS 2.0 财务10.29交付中的项目付款、费用报销、对公付款和借款只读归集。审批继续在飞书发起和审核；MMOS保存内容、附件引用和结论，不回写审批、不自动创建实际收款、付款、日记账或成本。真实审批人工验收由测试人员在获授权后执行。

## 先理解这条链路

飞书审批变化 → 财务机器人长连接接收 → 已持久化读取任务 → 现有Celery worker读取详情 → 数据库记录 → 财务页面。Beat只恢复已经存在的待处理任务，不自动发现或补采历史审批。

`FEISHU_FINANCE_APP_ID/SECRET`供机器人读取和接收使用。员工登录系统使用既有飞书SSO，两者保持分工。登录MMOS不会自动替应用配置飞书事件订阅。

## 一次性配置与公司来源

真实值放当前环境的私有文件，例如仓库根`.env`，不要提交。`.env.example`提供空模板。API、财务接收器、worker、Beat由同一Compose环境块读取下列配置：

| 配置 | 含义 |
| --- | --- |
| `FEISHU_CLIENT_ID/SECRET` | 现有登录应用，保持已有配置 |
| `FEISHU_FINANCE_APP_ID/SECRET` | 财务应用凭据 |
| `FEISHU_ALLOWED_TENANT_KEYS` | 已核实允许的飞书企业标识 |
| `FEISHU_FINANCE_APPROVAL_TENANT_KEY` | 本财务应用使用的企业标识，须在允许列表内 |
| `FEISHU_FINANCE_APPROVAL_DEFINITIONS` | 四类审批类型到真实流程编号的JSON映射 |
| `FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS` | 已核实的真实控件映射JSON，类型与流程编号必须一致 |
| `FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED` | 默认`false`；平台订阅和运行准备就绪后才显式开启 |

旧环境缺少或留空财务JSON配置时，Compose传入有效的空对象`{}`，不会因默认关闭的财务功能阻断ERP、worker或Beat启动；空配置仍无法通过财务预检。

四类类型为`PROJECT_PAYMENT`、`EXPENSE_CLAIM`、`CORPORATE_PAYMENT`、`LOAN_REQUEST`。流程和控件编号由真实定义核对，不按审批名称猜测，也不把测试编号写成默认值。已有本地映射可继续使用；将来部署别的环境时需注入该环境自己的值。

初始化根据`--login-user-id`指定的现有、有效飞书登录绑定核实企业，不按姓名或邮箱匹配。该用户已经关联有效公司时，可以省略`--company-id`；显式指定的公司必须与其公司一致。在兼容的LEGACY模式下，如果本人已验证登录但人员尚未维护公司，需显式指定当前唯一有效根公司；不会为此修改人事资料。GRANULAR模式缺少人员公司时拒绝初始化，需先按组织权限完成公司归属。

`--confirmed-by`是执行配置的管理员账号，需具备现有全量`integration.manage_mapping`管理范围。财务查看/重读权限不等于配置权限。命令不自动给账号、人员或角色授予权限。

## 升级前备份

先停止本环境接收器，按已有数据库备份规范保存完整备份，并在隔离库验证能够恢复。已有迁移不得改写、fake或跳过，不能通过删除数据库卷升级。下面的命令只生成备份并校验归档可读取；它不能代替隔离恢复演练。

在仓库根目录的PowerShell中定义同一套Compose参数：

```powershell
$financeCompose = @('compose', '--env-file', '.env', '-f', 'deploy/compose/compose.yaml', '-f', 'deploy/compose/compose.dev.yaml', '--profile', 'finance-events')

docker @financeCompose stop feishu-finance-approval-listener
New-Item -ItemType Directory -Force .tmp/finance-approval-backup | Out-Null
$financeBackupStamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$financeBackupName = "finance-before-upgrade-$financeBackupStamp.dump"
docker @financeCompose exec -T -e "FINANCE_BACKUP_FILE=/tmp/$financeBackupName" postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$FINANCE_BACKUP_FILE" && pg_restore --list "$FINANCE_BACKUP_FILE" >/dev/null'
docker @financeCompose cp "postgres:/tmp/$financeBackupName" ".tmp/finance-approval-backup/$financeBackupName"
```

生产使用主Compose文件时，去掉数组中的`compose.dev.yaml`两个参数。始终加载同一份私有环境文件。备份、日志和测试产物不提交。

## 构建、迁移与初始化

先准备同一版本镜像，再执行完整迁移图。接收器自身不会自动迁移，也不应在Gunicorn或runserver内部启动。

```powershell
docker @financeCompose config --quiet
docker @financeCompose build erp-server
docker @financeCompose run --rm --no-deps erp-server python manage.py migrate --plan
docker @financeCompose run --rm --no-deps erp-server python manage.py migrate --noinput
```

初始化命令默认只读预览，填写现有管理员和本人登录账号的ID。`--company-id`只在上文明确的场景指定；不要复制其他环境的数据库ID。

```powershell
docker @financeCompose run --rm --no-deps erp-server python manage.py initialize_feishu_finance_approvals --confirmed-by <管理员ID> --login-user-id <本人账号ID>
# 核对预览后，增加 --apply 才保存配置：
docker @financeCompose run --rm --no-deps erp-server python manage.py initialize_feishu_finance_approvals --confirmed-by <管理员ID> --login-user-id <本人账号ID> --apply
```

首次保存会建立已核实的财务配置并启用读取/审批读取，保留审计。重复执行同一有效配置保持幂等；已有配置被暂停时会拒绝本初始化命令，不会静默恢复。已有企业/公司冲突会失败，不自动改绑，也不覆盖人事或其他应用配置。不创建演示审批，不开启监听，不调用飞书订阅接口。

## 只读预检与后台启动

```powershell
docker @financeCompose run --rm --no-deps erp-server python manage.py listen_feishu_finance_approvals --check
```

预检检查财务应用、企业白名单、公司读取配置、流程与字段映射、数据库迁移和SDK。监听开关仍为`false`时可以先检查准备情况；实际接收进程必须显式启用开关。预检不访问飞书，不修改数据库，也不能证明外部订阅有效或worker在线。

由财务应用开发/管理人员核对飞书原生审批实例事件及四类审批定义的订阅，采用项目既有SDK长连接方式。核对通过并允许接收真实通知后，将私有环境文件中的`FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED`设为`true`，重新加载全部进程的配置：

```powershell
docker @financeCompose up -d --force-recreate erp-server celery-worker celery-beat feishu-finance-approval-listener
docker @financeCompose ps erp-server celery-worker celery-beat feishu-finance-approval-listener
docker @financeCompose logs --tail 50 feishu-finance-approval-listener celery-worker celery-beat
```

只复用现有的一套worker和Beat，不另开财务scheduler。普通`up`不会启动带`finance-events` profile的接收器；显式profile也不会把默认关闭的监听开关自动改为true。接收器没有入站端口，禁用人事监听/执行开关，失败最多由Compose重启三次。

开发模式会把当前后端源码只读挂载到接收器。修改SDK接收或Celery任务代码后，重启相关进程；只修改环境变量时使用上面的`up -d --force-recreate`重新创建。依赖或镜像变更先build。原生进程也使用同一配置：

```powershell
uv run --locked --project apps/erp-server --env-file .env python apps/erp-server/manage.py listen_feishu_finance_approvals --check
uv run --locked --project apps/erp-server --env-file .env python apps/erp-server/manage.py listen_feishu_finance_approvals
```

原生接收器以Ctrl+C停止。Redis、worker、Beat按现有部署方式运行；不要把原生和容器接收器对同一应用重复启动。

## 停止与恢复

```powershell
docker @financeCompose stop feishu-finance-approval-listener
# 只有准备停止整套本地后台时才同时停止共享进程：
docker @financeCompose stop celery-worker celery-beat
```

上述stop只停止新的财务事件接收，不取消已排队读取任务；现有任务仍受当前读取配置和权限校验。需要暂停全部来源读取时，由管理员按配置维护流程停用读取，不能仅以接收器停止判断全部后台已停。保留历史审批与失败记录，不删除记录或回滚已应用迁移来消除提示。恢复先预检，沿用原配置身份，不创建第二份同源记录。

## 给测试人员的真实验收清单

自动化结果只能证明代码和合成协议的行为。以下真实步骤由获授权测试人员执行，不能写成开发期间已经通过：

1. 核对财务应用身份、实际公司、四类流程和应用/定义订阅，确认只测试允许的审批，不操作正式员工的生产审批来凑验收。
2. 先选一类获授权测试审批，产生实际状态变化。接收器有连接证据后，还须出现事件留存、本地读取任务成功和记录成功读取时间；只有“进程运行中”不算成功。
3. 用财务账号查看页面、刷新详情并下载一个有权限的附件；核对真实结论、原币种金额、项目多行、附件来源。PM/PMO不得通过列表、详情或下载访问财务内容。
4. 同源更新只更新原记录，重复通知和重试不新增有效审批。拒绝、撤销等不能继续显示为有效通过金额。
5. 制造经授权的读取失败或停用来源，旧成功内容应保留，同时记录本次失败原因；恢复后有限重试可追溯。不要用伪造回执代替飞书真实通知。
6. 对其余三类重复关键步骤，覆盖项目付款缺字段、对公付款外币及附件过期/不可访问样例；无实际样例的分支明确标为待验收。
7. 验证读取审批、下载附件和重复事件均不新增实际收付款、日记账或成本，原飞书单据保持原样。

当前不自动补采启用前的历史审批。如测试需要历史数据，应另行确认范围、权限和补采方案；页面“重新读取”仅处理已有记录，不能发现尚未保存的历史实例。
