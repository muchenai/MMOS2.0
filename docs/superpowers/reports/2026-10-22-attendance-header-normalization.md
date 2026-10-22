# 出勤提报表头兼容修复与局域网验证

## 范围与根因

- 单项目提报使用 `read_project_table_source(header_profile="ATTENDANCE")`，原实现仅 trim 后精确匹配表头。
- 模板的必填星号、内部换行、半角括号及已确认的 I/K 列备注别名导致字段缺失，继而误报人员无法识别。
- 多项目读取已有规范化逻辑，但单项目入口没有复用。本轮抽取公共规范化函数，两个读取入口共用；不改变数据单元格。
- 不改变 OUTPUT 表头语义、稀疏更新、人员身份/项目范围校验、重复工号拒绝、批次关键列/未知列/版本校验。
- 不修改模型、路由、契约、前端或业务库，不改月份、不重提真实数据。

## 修改文件

- `apps/erp-server/src/modules/integration/attendance_headers.py`：公共表头规范化。
- `apps/erp-server/src/modules/integration/use_cases/attendance_sheet.py`：批次读取复用公共函数。
- `apps/erp-server/src/modules/integration/use_cases/project_tables.py`：单项目 ATTENDANCE 候选行识别和列映射同时规范化，保留列位置及重复列拒绝。
- `apps/erp-server/src/modules/integration/tests/test_attendance_sheet.py`：单项目真实读取边界、schema-only、I/K 别名和原始值不变。
- `apps/erp-server/src/modules/integration/tests/test_project_tables.py`：重复规范化列、歧义表头、空列偏移。
- `apps/erp-server/src/modules/annotation/tests/test_monthly_attendance.py`：提报→真实读取器→有效数据；重复工号保留旧值；未知工号不按姓名匹配及跨项目拒绝。

## 验证证据

- 干净基线：相关 integration 测试 94 项通过。
- RED：新增解析 8 项失败、业务入口 3 项失败，均为预期原因。
- GREEN：integration 102 项通过；新入口 3 项通过。
- 最终相关回归：8 个出勤/解析测试文件，**241 项通过，95.46 秒**。独立 PostgreSQL 18 / Redis 8，合成人员数据、模拟外部读取，无真实飞书/TOS 写入。
- `pnpm verify:static` 通过（共享 Ruff 范围与 ESLint）。
- `manage.py check` 通过；`makemigrations --check --dry-run` 无变化；`git diff --check` 通过。
- 独立只读代码审查通过。未声称全后端/全前端或远端 CI 全量通过。
- JUnit：隔离工作区 `scratch/attendance-header-regression.xml`（不进入 Git）。
- 用户授权提交推送后的再次复核：同 8 个文件 **241 项通过，145.32 秒**；共享静态检查、Django check、迁移漂移检查再次通过。使用新建独立测试容器，不访问业务库；JUnit 为 `scratch/attendance-header-precommit.xml`。

## 已授权的局域网定向部署

用户批准验证后同步局域网、重启相关后端与出勤 Worker。不升级整套 main，以免带入其他迁移和并行改动。

部署前校验两处目标旧文件均与本次测试基线相同；仅下发上述 3 个生产文件，部署后核对内容与通过测试的版本一致（CRLF/LF 不同已单独排除）。

- 后端实际源码：`D:/work/mmos-private-backups/flexible-project-groups-release-20261022/source`。
- 出勤 Worker 实际源码：`C:/Users/Administrator/.codex/worktrees/lan-main-759452a/Intelligent Business Analysis Platform`。
- 源文件回退备份与启动日志：`D:/work/mmos-private-backups/attendance-header-hotfix-20261022`，不含数据库备份或真实工资数据。
- Worker 停止前 active=0。定向 Celery warm shutdown 未收到回复，但后续已确认旧 Python 进程退出，再启动新进程，未同时运行两个出勤 Worker。
- 后端 8080 新进程启动；`/health/ready` 的 database/cache 均 ok。
- 局域网 `http://192.168.90.16:4175/` 返回 200；同源 `/api/v1/health` 返回 ok；出勤 Worker 定向 ping 返回 pong。
- 两个实际 Python 运行环境均以纯内存合成模板验证：11 列识别、0 列缺失。未调用真实提报入口进行业务写入。
- Beat、前端进程、HR 容器与业务开关未修改。旧失败记录仍保留失败状态、读取次数未增加，无由该提报产生的有效行。

## 用户复测与交付状态

核对源表标题月份与提报月份一致后，新建提报复测；旧失败记录属于历史快照，不因部署自动变成成功。此次只修复表头解析，人员不在项目、重复工号等真实业务异常仍应被阻止。

修复分支为 `codex/attendance-header-normalization`。实施完成时尚未提交、合并或推送；用户随后授权提交并推送该分支，不包含合并 main。具体提交及远端同步状态以 Git 记录为准。

局域网运行的是原发布版本加本次三文件修复，不代表整套 main 已部署。
