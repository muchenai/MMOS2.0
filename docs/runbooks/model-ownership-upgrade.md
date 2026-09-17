# 模型归属纠偏：升级手册与执行记录

日期：2026-09-17。分支：`codex/module-ownership-correction`。

## 结论

代码搬迁、服务边界、回归测试、备份恢复、隔离库正反向迁移及原库升级已完成。
原库 `enterprise_erp` 已应用本轮 7 个新增迁移；Web/Worker/Nginx 已使用新镜像恢复。
这是当前本地 Docker Compose 环境的执行记录，不代表其他服务器已经升级，也不代表审批业务已可上线。
审批回调在 Nginx 与 Django 双层固定返回 503；不接收事件、不回显 challenge，不提供绕过验签的启用开关。

## 改造内容

- annotation 原有 72 个模型：44 个迁入所属模块，28 个保留并拆分文件。
- 新增 7 个 migration，CreateModel/DeleteModel 只作用于 Django state，不创建或删除业务表。
- 最终 annotation 0007 原子迁移 ContentType 标签，保留 ID；默认权限在历史身份改名时改 codename，保留权限 ID 和用户/组关联。
- 目标 ContentType 或权限标签冲突即中止，不自动合并、不删除旧权限。
- IAM 原登录身份表保留；另一套 JSON 身份结构作为 LegacyFeishuIdentity 隔离。
- HR 用例拆为 probation、assignment、lifecycle；集成拆为 events、approval_instances；跨模块经 services.py。
- 当前 API 契约快照明确审批回调不可用（503）；与 Django 和 Nginx 的实际响应一致。旧的未验签请求处理已移除，内部事件服务保留供后续完善，不对外调用。
- 12 个历史迁移均有冻结哈希校验；仅对其中 8 个已应用且格式不符合现行 Ruff 的文件做精确格式豁免，Lint 不豁免，新迁移不豁免。哈希统一 LF 以适配 Git 正常跨平台换行转换。

## 备份与隔离环境

实际本地数据库为 PostgreSQL 18.6，地址 localhost:5432，数据库和用户均为 enterprise_erp。
Redis 宿主端口为 6380；容器网络内为 redis:6379。

受限备份路径：`.data/backups/architecture-20260917/enterprise_erp.dump`。
该目录已禁用继承 ACL，仅授予当前 Windows 账户访问；被 .gitignore 排除，禁止上传或提交。

备份 SHA256：`60F07C6DF0E380F722007F11765C6380419FB537A569197667497BB248D0CDC6`。

已使用 pg_dump 18.6 的 custom 格式备份，pg_restore --list 检查后真实恢复到：

- `erp_arch_restore_20260917`：原库恢复演练，已完成升级→回退→再次升级。
- `erp_arch_fresh_20260917`：从空库重放完整迁移图，已完成，并用于 Playwright 测试。

保留上述两个演练库和备份，不自动删除。容器内临时归档 `/tmp/erp_arch_20260917.dump` 同样保留；后续可按数据保留要求单独清理。

恢复库初始有 90 张表、合计 461 行（其中 345 条权限、86 条 ContentType、30 条迁移记录）；业务表当时为空。
因此另外在自动化测试中为全部 44 个迁出模型注入非空合成记录、权限、用户、组和 admin LogEntry，以验证非空数据和关联保留，不能仅用空表证明迁移正确。

恢复演练逐表比较行数、全行内容 HMAC 摘要和索引/约束摘要，并核对序列；不输出敏感行值。
正向迁移仅 auth_permission、django_content_type、django_migrations 有预期变化；只有 django_migrations 序列推进。
ContentType 和权限逐条符合冻结映射，ID 和关联均保留；回退后所有表摘要、ContentType 和权限与备份初始状态一致。

## 已执行命令及结果

后端命令工作目录为 `apps/erp-server`，pnpm 与 Docker 命令在仓库根目录。

| 命令/检查 | 结果 |
| --- | --- |
| `uv sync --locked --dev` | 成功，锁定依赖未升级 |
| 改造前 `uv run pytest` | 84 passed |
| 新增归属测试首次执行 | 44 failed、30 passed，确认检出错放模型 |
| `uv run ruff check .` | 最终通过 |
| `uv run ruff format --check .` | 最终通过，8 个明确冻结的历史文件例外 |
| `uv run python manage.py check` | 通过 |
| `uv run python manage.py makemigrations --check --dry-run` | No changes detected |
| `uv run pytest` | 全量 235 passed |
| `uv run python manage.py sqlmigrate annotation 0007` 及六个目标迁移 | 业务表 DDL 为 no-op；权限搬迁为 RunPython |
| `pg_dump -U enterprise_erp -d enterprise_erp -Fc -f /tmp/erp_arch_20260917.dump`（postgres 容器） | 成功 |
| `pg_restore --exit-on-error -U enterprise_erp -d erp_arch_restore_20260917 /tmp/erp_arch_20260917.dump`（postgres 容器） | 成功 |
| 设置 POSTGRES_DB 为两个隔离库后分别执行 `uv run python manage.py migrate --noinput` | 均成功 |
| MigrationExecutor 定向回退及重新升级（仅恢复演练库） | 成功，摘要与权限校验通过 |
| `pnpm contracts:check` 首次 | 失败：此前审批回调路径未导出到快照 |
| `pnpm api-client:generate` 后再次 `pnpm contracts:check` | 成功 |
| `pnpm verify:frontend` | ESLint、TypeScript、9 项 Vitest、Vite build 全部成功 |
| `docker compose -f deploy/compose/compose.yaml config --quiet` | 成功 |
| `docker compose -f deploy/compose/compose.yaml build erp-server` | 成功，仅构建，未替换运行容器 |
| `POSTGRES_DB=erp_arch_fresh_20260917`、`REDIS_URL=redis://localhost:6380/0` 下 `pnpm test:e2e` | 4 passed；合成登录页面测试不等于真实飞书授权成功 |
| 新镜像临时容器 localhost:18081 的 GET `/health/live`、`/health/ready`、`/api/v1/` | 均为 200；ready 的 PostgreSQL/Redis 均正常，临时容器已停止并移除 |

中间修复记录：新迁移的 dependency 最初被生成成 list 而非 tuple，已纠正；迁移测试初版历史 registry 未包含 admin，已补全。未通过忽略测试解决。
最终回归还发现既有 SSO 并发测试的连接泄漏：线程 finally 中 close_old_connections 不会关闭尚有效的持久连接，造成测试库 teardown 警告。新增线程退出连接状态断言复现两项失败后，改为线程内 connection.close，保留并发业务断言；不修改生产登录逻辑。
前端构建有单包超过 500 kB 警告；未调高阈值隐藏警告，不阻塞此次结构纠偏。

## 通用存量升级步骤

本次原库已按下述步骤完成，证据见后文“原库最终升级记录”。以后升级仍须重新验证前置条件，不直接复用本次数据库状态或备份。

1. 确认维护窗口及所有使用该库的本地/容器进程。原 Web/Worker 运行的是旧镜像，不可只更新数据库后继续使用旧权限标签。
2. 审批回调缺少安全校验，且原旧镜像可能尚未包含此入口。发布新镜像前必须先关闭该回调对外访问或完成安全修复；本轮未擅自扩大范围实现验签。
3. 停止业务写入后重做当前时点备份；本次演练备份不是未来升级时点的最终备份。验证可以恢复，再继续。
4. 保存当前镜像 ID、环境配置来源和回退用的完整旧工作树。仓库此前大量实现未提交，不能用 main 的旧提交替代真实升级前代码。
5. 维护窗口内停止 nginx、celery-worker、erp-server；不要停止或删除 postgres、redis、数据卷。
6. 通过新镜像执行完整 migrate，不能单独执行目标模块迁移后启动服务；检查迁移图及权限冲突。
7. 逐表核对业务摘要、约束和权限映射；成功后启动同一版本 Web/Worker，再恢复 Nginx。检查 live、ready、API 和已有登录授权。
8. 不执行 remove_stale_contenttypes、不 fake、不 flush、不删表重建。不以外部飞书/TOS 凭证不可用伪装成功。

## 回退

必须停写，使用保留新增迁移文件的代码执行 MigrationExecutor 回退目标：

```python
old_targets = [
    ("annotation", "0006_integrationinboxevent_event_id_and_more"),
    ("hr", "0001_initial"),
    ("iam", "0002_oauthattempt_user_auth_version_feishuidentity_and_more"),
    ("audit", "0002_auditevent_target_user_alter_auditevent_actor"),
    ("approval", None), ("integration", None), ("payroll", None),
]
```

先查看迁移计划；仅允许反向执行本次七个新增迁移。回退后核对原 ContentType、权限和业务摘要，随后恢复完整旧代码/镜像。
不能只回退 annotation 0007 然后启动应用，否则其他模块仍保留中间模型 state。
后续若已经有依赖这些迁移的业务升级，先重新评审回退范围，不直接套用本步骤。

## Review 与未完成事项

本次本地审查未发现新增的物理删表、跨模块业务写入或权限关联丢失；自动化扫描并非任意反射/动态 SQL 的完整证明，后续仍需 review。

以下旧问题明确未在本轮实现：审批验签/租户验证及重放防护、JSON 事件接收、可靠入队与详情拉取、审批首次 PENDING 快照更新、生效日期调度、并发幂等约束、外部部门岗位映射及完整数据范围权限。
未验签对外入口的风险已通过双层关闭隔离；该措施不能等同于完成审批接入。恢复接入时必须重新评审安全实现与测试，不得仅删除 503 拦截。
HR JSON 骨架、历史财务采购骨架不代表完整建模或可上线业务。

未清理空的 hr/services 目录：目录没有文件，不是可导入服务包；清理操作被环境策略拒绝，未绕过执行，不影响现有 services.py 导入。
代码保留在当前分支工作树，未自动合并或推送；为了不把原有未提交工作混入提交，本轮也未执行分任务提交。

## 原库最终升级记录（2026-09-17）

### 授权与维护窗口

用户明确授权“先隔离未验签审批回调的对外入口，再短暂停机完成原库升级”。
主维护窗口从 08:18:33 UTC 发起停止，到 08:20:29 UTC 完成恢复后的健康及 Worker 检查，共约 116 秒；这是包含校验的窗口上界，不是逐秒测量的 HTTP 不可用时长。
随后为统一 503 响应契约，仅再次更新 Nginx 镜像并短暂重建入口容器，未再次停止 Web/Worker/数据库。

执行前 Worker 的 active/reserved/scheduled 均为空。停写后仅看到一个 idle 的 Navicat 会话，未强制断开、未终止用户查询，并已提示维护期间不要写入。
PostgreSQL 与 Redis 的容器 ID 分别仍为 `8b93cdeb64d0…` 和 `896f6039c2f3…`；未重启、重建或删除其数据卷。
旧容器停止记录中 Web/Worker 的退出码为 137（停止后被终止），并不将其描述为完整优雅退出；此前已确认没有活动/预留/定时任务，升级后再次验证 Worker 响应。后续应专项验证进程信号和停止宽限期。

### 最终备份及回退运行材料

目录：`D:/project/Intelligent Business Analysis Platform/.data/backups/architecture-20260917/`。
已再次核对 ACL，仅当前 Windows 用户可访问（关闭继承）；整个 `.data` 被 Git 忽略。

| 文件/对象 | 用途与验证 |
| --- | --- |
| `enterprise_erp-final-0818.dump` | 停写后的最终原库 custom-format 备份；SHA256 `22654405D7F0A88A7F3E82BE9D0EF8F5330AF0568244881B84D46F3647376717` |
| `erp_final_restore_20260917_0818` | 新建独立库，真实恢复上述备份；恢复后全表摘要/约束/序列/权限与停写原库完全一致，再用新镜像完整升级成功 |
| `/tmp/erp_final_20260917_0818.dump` | PostgreSQL 容器内备份副本，umask 077 创建；保留，未自动删除 |
| `erp-server-before-ownership.tar` | 升级前运行容器的 rootfs 导出（不是数据库备份，不包含 Docker 挂载卷）；SHA256 `40BCF37B4C654561013EE14697C953586E64DC8E75F5584966828711E2F80D1A` |
| `enterprise-erp-server:pre-ownership-20260917` | 从 rootfs 导入的本地回退镜像；只重建非敏感 PATH/工作目录等配置，真实凭证仍从原 Compose 环境注入；Django check 及 Django/Celery 运行时导入验证通过 |
| `enterprise-erp-nginx:pre-ownership-20260917` | 保留旧 Nginx 镜像；回退也必须挂载仓库中当前隔离配置，不得恢复未隔离入口 |
| `nginx-before-isolation.conf` | 原入口配置，仅用于取证；不是应直接恢复的安全配置 |
| `rollback.compose.yaml` | 本地镜像覆盖文件；与原 Compose 联用，保留原环境变量与数据卷，并挂载当前隔离配置 |

旧后端原镜像层已缺失，`docker tag` 及 `docker commit` 均失败；没有将失败标为回退成功。
`docker export` 原运行容器成功后再 `docker import`，补充可运行镜像；使用原 Compose 注入环境的检查通过。
首次用 `docker run --env-file .env` 单独检查失败（缺少 Compose 提供的默认配置）；改为真实 Compose 配置后通过，并逐键比较新旧 Web 的 Compose 环境值一致，仅输出差异键清单（为空），没有输出密钥。
rootfs、备份和本地回退镜像均不得上传公共仓库或注册表。

回退时先停写，按上文 MigrationExecutor 目标仅回退本轮七个迁移，核对摘要，再使用以下覆盖文件恢复旧运行代码；本次未在原库执行回退：

```powershell
docker compose -f deploy/compose/compose.yaml -f .data/backups/architecture-20260917/rollback.compose.yaml up -d --no-deps --no-build erp-server celery-worker
docker compose -f deploy/compose/compose.yaml -f .data/backups/architecture-20260917/rollback.compose.yaml up -d --no-deps --no-build nginx
```

上述导入镜像的启动命令由 Compose 提供，不可假定单独 `docker run` 无命令即可启动。
已有原库升级后新数据时，不得直接用旧备份覆盖原库；优先已验证的可逆 state/权限迁移，必要时重新评审数据恢复策略。

### 原库逐项对账

快照采用只读 SQL，业务行以全字段 HMAC 摘要比较，不输出行明文。

| 验证项 | 升级前 | 升级后/结论 |
| --- | --- | --- |
| 物理表数 | 90 | 90，不新增、不删除业务表 |
| ContentType 数 | 86 | 86，44 个迁出模型的 app/model 标签逐条符合冻结映射，原 ID 不变 |
| 权限数 | 345 | 345，ID/content_type_id 保留；历史 FeishuIdentity 的默认权限 codename 按方案改名 |
| Migration 记录数 | 30 | 37，完整应用本轮七项 |
| 有内容变化的表 | — | 仅 `django_content_type`、`auth_permission`、`django_migrations`，均为预期 |
| 其他 87 张表的行数与完整行摘要 | 已采集 | 全部一致，包括用户、用户角色/权限关联和历史业务表 |
| 全部表的索引及约束摘要 | 已采集 | 全部一致 |
| 序列变化 | 已采集 | 仅 `django_migrations_id_seq` 推进 |
| 审批收件箱事件 | 0 | 回调探测及浏览器测试后仍为 0，没有把探测写为业务事件 |

注意：原库此时业务表为空，不代表其他环境或飞书数据为空。非空迁移安全性由前文全部 44 个迁出模型的合成数据测试、权限关联及恢复库回退测试补充验证。

### 本轮实际命令和结果

| 实际命令（缩写 `compose` 均展开为 `docker compose -f deploy/compose/compose.yaml`） | 结果 |
| --- | --- |
| `uv run pytest tests/test_approval_callback_isolation.py`（实现前） | 4 failed，旧入口返回 422 而非固定隔离响应 |
| 同一测试（实现后） | 4 passed；初版 tuple 响应有弃用警告，改为 Ninja `Status` 后全套无该警告 |
| `pnpm verify:backend` | Ruff check、170 文件 format check、Django check、Migration 漂移检查通过；239 passed |
| `pnpm api-client:generate`、`pnpm contracts:check` | 成功，契约声明固定 503，不声明可接收事件 |
| `pnpm verify:frontend` | ESLint、TypeScript、Vitest 9 项、Vite build 成功；保留大包警告 |
| `compose config --quiet` | 成功，未输出解析后的密钥配置 |
| 旧/新 Nginx `nginx -t`，先复制隔离配置并 reload | 成功；reload 完成后两个回调路径均 503，live 200 |
| `compose build erp-server nginx` | 成功 |
| `compose run --rm --no-deps erp-server python manage.py migrate --plan` | 只有本轮七个预期迁移 |
| `compose stop nginx celery-worker erp-server` | 已停止指定三个服务；PG/Redis 保持运行 |
| `pg_dump -U enterprise_erp -d enterprise_erp -Fc -f /tmp/erp_final_20260917_0818.dump`（postgres 容器） | 成功 |
| `pg_restore --exit-on-error -U enterprise_erp -d erp_final_restore_20260917_0818 /tmp/erp_final_20260917_0818.dump` | 成功，恢复库与停写原库摘要一致 |
| `compose run --rm --no-deps -e POSTGRES_DB=erp_final_restore_20260917_0818 erp-server python manage.py migrate --noinput` | 成功 |
| `compose run --rm --no-deps erp-server python manage.py migrate --noinput` | 原库全部七个新增迁移成功，逐表核验通过 |
| `compose up -d --no-deps --no-build erp-server celery-worker`，随后同参数启动 nginx | 成功，Web/Worker 使用同一新镜像 |
| 实际 HTTP GET `/`、`/health/live`、`/health/ready`、`/api/v1/`、`/api/v1/iam/session` | 全部 200；匿名 session 接口成功不代表真实 SSO 登录完成 |
| 对外入口及容器内直连 POST 审批回调 | 均 503，不回显 challenge、不写入 inbox |
| `compose exec -T celery-worker celery -A erp_server inspect ping --timeout=5` | 1 node online / pong |
| `E2E_BASE_URL=http://localhost` 下 `pnpm test:e2e`（4 项旧测试） | 4 passed |
| 新增入口响应契约测试后同命令 | 1 failed、4 passed，准确检出 Nginx 缺少 `message` |
| 补齐 Nginx 响应，`compose build nginx` / `compose up -d --no-deps --no-build nginx` 后同命令 | 5 passed，包括真实入口拒绝测试；有终端颜色环境变量警告 |
| 新运行容器中 `python manage.py migrate --check`、`makemigrations --check --dry-run`、`check` | 全部通过 |
| `git diff --check` | 通过；Git 换行转换提示不是检查失败 |

### 本轮隔离补丁文件

- 后端：`apps/erp-server/src/modules/integration/api.py`。
- 契约：`contracts/openapi/schema.json`、`packages/api-client/src/generated/schema.d.ts`。
- 部署：`deploy/compose/nginx.conf`。
- 测试：`apps/erp-server/tests/test_approval_callback_isolation.py`、`tests/e2e/specs/approval-callback.spec.ts`。
- 文档：`README.md`、本手册、2026-09-17 架构设计及执行计划。

此次 review 未发现隔离补丁的业务写入或绕过入口；补齐了 Nginx/后端错误响应字段不一致。
真实飞书授权、TOS 访问和审批业务同步未在本轮进行真实联调，不能宣称通过。
关闭期间的审批事件不会入本地 inbox；恢复接入前需从飞书按时间范围核对/补拉，不能假设飞书无限重试会补齐所有事件。

## 本地提交整合（2026-09-17）

用户随后授权整理提交并本地合并到 `main`。架构纠偏、必要的既有基础代码/历史迁移、入口隔离和验收文档整理为提交 `09555d2`；54 个无关草稿、图稿及授权截图未提交，逐文件 SHA256 核验保持不变。备份和密钥未纳入 Git，未推送远端。

合并后重新执行完整验收时发现 Windows 检出会把 TypeScript 客户端变为 CRLF，导致原有逐字节契约检查失败；同时 Python 导出器默认使用平台换行，JSON 在 Windows 输出 CRLF。初次合并后的 239 项后端测试通过，但该次整体验收因契约失败而中止，未将其记录为整体验收成功。

后续修复保持字节级校验不变：仅对两份生成契约文件配置 `.gitattributes` 的 `text eol=lf`，并在 OpenAPI 导出器显式指定 `newline="\n"`。新增真实子进程导出测试先在 Windows 复现失败，再修复；重新生成后 JSON 和 TypeScript 均为 LF，契约内容无业务变化。未更改全仓换行策略或历史迁移，未改动运行中服务。
