# PM 月度出勤

「产出出勤 → 出勤提报」打开 `/attendance`。每位归属 PM 每个自然月有一张月表。PM 可以导入飞书整表，PM 和获授权的 PA 也可以按项目或部门手工填报。PA 操作会同时记录归属 PM 和实际提交人。提报记录中的「历史迁入」表示这条出勤来自旧系统。需追溯原项目提报时，由归档保管人用月表变更 ID 在受限归档的 `ImportReceipt` 中查找对应的旧记录。

## 提报与生效

在“提报出勤 → 飞书表格导入”中点“下载模板”。将模板的 A3:J3 整段复制到飞书表格，保留 C3、E3、I3 括号前的单元格内换行，C3 的星号紧跟右括号。请从第 4 行开始填写数据。

表头不符时，按提报详情列出的列号核对源表。若提示飞书应用无权读取，请核对应用对该表的读取权限。修正后点“重试读取”或重新发起提报，刷新详情不会重新读取源表。

- 可提报本月和上月。以上海时间计算时限，统计月的次月 4 日零时起算逾期。系统在点击提交时冻结时刻。读表、重试或重新预览使用同一次提交的时限。逾期的整次变更由人事在一个待办中处理。审批通过后生效，退回保留理由和原有效版本。
- 飞书输入为电子表格子表，使用 b80c9d 模板第 3 行的 10 列固定表头，从第 4 行读取数据。表头顺序、换行、星号和「所在项目」文字必须与模板一致。项目编号和项目名须匹配。项目或人员无法识别、出现重复、存在异常行或源表为空时，应修正并重新提报。取消未确认的在线提报可以释放月表。
- 确认覆盖前，预览分别列出新增、更新和源表缺失的原有效行。确认的是整个月表。缺失行会生成有版本的移除记录，审批中及已退回的变更均保留原有效值。要保留某人，应先把该行补回源表再提报。
- 十列模板只提供出勤天数。首次在线导入的工资天数可为空，再次覆盖同一有效行时保留已记录的工资天数。手工填报继续校验工资天数和出勤天数。月度汇总只累加当前有效的出勤天数，项目和部门分别汇总。跨 PM 的同项目同人记录会提示核对。
- 部门归集核验有效工号、任职证据、归集权限和已知公司边界。短期兼职人员不能用此入口填报部门出勤。项目指标、项目出勤明细和人员调休依据都读取 PM 月表。在项目文档和提报详情中，提交人或有审核权限的人可以在有权读取每一行时打开飞书原表。同一子表被再次提报后，旧记录保留冻结行并隐藏实时原表链接。

## 权限与责任范围

| 权限 | 用途 |
| --- | --- |
| `annotation.view_monthly_attendance` | 查看授权范围内的出勤 |
| `annotation.submit_monthly_attendance` | PM 或具备对应对象代提范围的 PA 提报 |
| `annotation.review_monthly_attendance` | 审核授权范围内其他人提交的逾期变更 |
| `annotation.manage_attendance_scope` | 维护历史或协作 PM、项目、部门、有效月份及 PA 代理范围 |
| `annotation.view_attendance_month_summary` | 结合全量查看权限读取跨 PM 的人员月度汇总 |
| `annotation.reconcile_attendance_duplicates` | 结合全量查看和汇总权限记录疑似重复的核对结论 |

配置历史责任范围时按月份核实归属。项目的现任 PM 仅提供当前上下文。指定一项 PA 代提关系，只开放该关系涵盖的对象。迁移保留原查看、提交和审核三项权限的主键及用户、组、角色和范围配置。月表按归属 PM 和对象筛选出勤。原来可以查看全部项目、需要继续跨 PM 核对所有月表有效行的账号，应在兼容阶段核对其 `view_monthly_attendance` 和 `view_attendance_month_summary` 是否均为全量。由权限负责人确认后按既有授权流程配置，并用该账号核验历史月份的项目明细、合计及调休依据。

## 有旧数据的环境如何升级

**先使用已固定的兼容提交 `ea46519340c626c6e6f6ec59e5a060d12ab6f20d` 完成迁入和归档，再使用最终发布版本执行完整迁移。** 兼容提交 `ea46519340c626c6e6f6ec59e5a060d12ab6f20d` 已包含无归属待办检查（`unclassified_approval_task`）和移除版本链检查。以下命令用于经授权的维护窗口。选择实际运行的数据库、配置和镜像，并记录两次发布的提交号。空库安装可直接跳到最终版本，执行 `python manage.py migrate --noinput`。

### 1. 在兼容版核实旧业务

在停写前，先从业务库备份恢复一份隔离副本，用待发布的兼容版运行 `python manage.py showmigrations --plan`，核对该环境原镜像与待发布版本的迁移历史。若环境来自与发布主线分叉的迁移图，即使末尾编号相同也须比对迁移全名和依赖；不能用 `--fake` 跳过。先单独解决图的兼容性，在副本上跑通两阶段升级，再安排停写。核对 Web、Worker、Beat、任务路由和排队中的延迟重试，暂停受影响的新提报，待正常业务办结后停稳写入。使用兼容版的维护进程执行其完整迁移图。仅在该进程设置 `ATTENDANCE_MONTH_ENABLED=false`。

```console
python manage.py migrate --noinput
python manage.py preflight_attendance_month --json
python manage.py archive_project_attendance --list-blockers
```

预检列出旧有效行、原行和提交 ID、来源摘要、旧名册中的 PM 证据以及冲突。阻塞清单按类别列出记录 ID 和状态，包括未结束的旧提交、未确认批次、旧审批实例、可辨认的旧待办，以及缺失审批实例且无法辨认业务类型的待办（`unclassified_approval_task`）。最终迁移按同一清单拒绝升级。

对过期预览、缺失办理关系或无法辨认业务类型的待办，由业务负责人逐项核实来源，决定补办或受控终止，并留存操作人和原因。已明确属于其他业务的待办不因本次切换而关闭。等待、失败、驳回和未确认的记录按原性质归档。

### 2. 核定历史归属，预演并迁入

把人工已核实的结果保存为 UTF-8 JSON 数组。下面的数字仅示范文件结构，摘要取自本次预检。

```json
[{"legacy_effective_id":123,"owner_pm_id":45,"source_digest":"<本次预检的64位摘要>"}]
```

使用具备全量责任范围维护权限的实际账号。无有效行时省略导入，仍须核实有无旧历史并按下一步归档。

```console
python manage.py import_attendance_month --mapping reviewed.json --actor-id <用户ID>
python manage.py import_attendance_month --mapping reviewed.json --actor-id <用户ID> --apply
python manage.py preflight_attendance_month --json
```

第一条只预演，第二条才复制。相同映射可重复运行。来源变化、身份无法核实、同一新键的多岗位冲突会中止该次导入。逐条核对旧提交人、归属 PM、月份、项目、人员、岗位、提交与生效时刻、原始候选行及继承后的有效值。按月份、归属 PM、项目对账条数与出勤天数，核实新责任范围中的账号能查到相应月份。`ready=true` 之后仍须完成归档核验。

在安排停写之前检查预检输出的 `rows[].issues`。出现 `unresolved_person` 或 `missing_employee_no` 时，由人事和历史项目负责人按旧有效行 ID、原行 ID 及原提交 ID 查验身份凭据。只有外部主体标识、缺少可核实人员身份的有效行，当前月表无法承接。出现 `potential_new_key_collision` 时，按历史归属 PM、月份、项目和人员核对各岗位的原始有效行。若同一归属下确有多条有效岗位记录，当前月表也无法逐行承接。

这两类未解决的有效行都会阻止删表。保留兼容版和原有效数据，将记录 ID、来源摘要及业务负责人的核对结论纳入升级清单，暂缓该环境的切换。需要支持新的身份或多岗位口径时，先由业务负责人确定映射与核算规则，再补充迁入实现和对账演练。改派 PM、合并天数或仅归档有效行都会改变已有业务事实。

### 3. 归档并在停写状态下复核

在受限目录中给归档选择一个新文件路径。另在独立受限位置准备 Fernet 密钥文件。密钥内容为 URL-safe Base64 编码的 32 个随机字节。禁止将密钥材料或解密后的行写入终端日志。以下示例使用预先建好访问控制的目录，并以独占创建方式保存密钥。

```powershell
$env:MMOS_ATTENDANCE_RETIREMENT_ARCHIVE = '<归档文件的绝对路径>'
$env:MMOS_ATTENDANCE_RETIREMENT_KEY_FILE = '<独立密钥文件的绝对路径>'
python -c "import os; from cryptography.fernet import Fernet; f=open(os.environ['MMOS_ATTENDANCE_RETIREMENT_KEY_FILE'],'xb'); f.write(Fernet.generate_key()); f.close()"
python manage.py archive_project_attendance --archive $env:MMOS_ATTENDANCE_RETIREMENT_ARCHIVE --key-file $env:MMOS_ATTENDANCE_RETIREMENT_KEY_FILE
```

使用已有密钥时从归档命令开始。归档包括五张旧业务表、映射表、相关审批任务与决定、审计和新旧 ID 对照。每条记录加密，末尾清单包含各类记录的计数和 SHA-256 摘要。命令在锁内读取并验证迁入凭据，再解密复核生成文件。同一路径重跑会复核已有内容。将归档和密钥分开保管，保存命令输出的计数，在隔离恢复库用同一命令复核已有归档。

### 4. 用最终版执行完整迁移并恢复服务

把已复核的归档和密钥以只读方式提供给最终版的**迁移进程**，让两个 `MMOS_ATTENDANCE_RETIREMENT_*` 环境变量指向它实际可读的绝对路径。容器内请使用容器内路径。独立保管其他归档副本。从该版本执行：

```console
python manage.py migrate --noinput
python manage.py check
```

`annotation.0164_retire_project_attendance` 在同一 PostgreSQL 事务内锁表、检查在途业务、重算归档、核验原始迁入凭据、后续有效版本和权限，最后删除五张旧业务表及映射表。归档缺失、内容漂移、映射不唯一或权限冲突会使这条迁移回滚。记录原因，回到兼容版核对后重试。`0165_attendance_month_read_index` 为运行状态页建立在线读取索引。完整迁移结束后再启动同版本服务。

最终版直接运行 PM 月表。可从部署配置移除旧切换变量。核实实际队列路由、Worker 订阅和 Beat 覆盖配置，在线读取任务为 `modules.annotation.tasks.read_attendance_month_change_task`，每 60 秒投递的恢复任务为 `modules.annotation.tasks.recover_attendance_month_changes_task`。读取上限 3 次、投递上限 6 次、租约 5 分钟。运行状态页只统计在线读取，按真实读取时刻显示最近成功，终态失败记录完成时间。

使用普通 PM、PA、仅审核、仅查看、仅配置及无权限账号验收访问范围、逾期审批、当前有效行、项目指标、历史迁入记录和旧书签跳转。新出勤事实从新版取得，旧项目提交及批次 ID 仅供归档对照。

### 隔离浏览器验收

从仓库根目录运行 `pnpm --dir tests/e2e exec playwright test --config playwright.attendance-ui.config.ts`。该套件自启本地管理端，以模拟接口验证桌面与手机布局、提交确认、代提、审批和历史迁入展示，不需要业务库。真实 Session 流程用 `pnpm test:e2e:project --mode GRANULAR monthly-attendance.spec.ts`；仍需支持 LEGACY 权限模式时，再把 `GRANULAR` 换成 `LEGACY`。这两个名称指权限模式，使用的都是同一套 PM 月表。真实 Session 用例使用运行器自建测试库和合成飞书数据，不等于线上飞书联调。

## 恢复

迁移被拒绝时先处理报出的阻塞，保留原数据。删表迁移不可逆。若切换后需要恢复，先停写并保留切换后新增的业务记录，再从经验证的备份恢复到隔离库，核对新增记录的重放与对账方案后执行经授权的恢复。归档用于追溯和对账，数据库备份用于完整恢复。
