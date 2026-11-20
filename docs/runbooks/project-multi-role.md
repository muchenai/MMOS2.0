# 项目 PA / QA 多人配置

2026-10-20：隔离工作区实施与验收完成，本文记录功能、迁移边界和各阶段测试证据。用户随后授权提交、合并并仅向局域网部署；实际发布状态以 [局域网发布说明](lan-only-deployment.md) 指向的受限发布记录为准，不能仅凭测试通过判断已经上线。

## 使用与接口

普通立项、子项目立项、项目资料编辑以及项目详情“项目人员 → 配置项目人员”支持 PA、QA 负责人选填多选。项目 PM、代理 PM、带教 PM 保持单选。按姓名或工号搜索，选择标签包含姓名及工号；同一人可以兼任 PA 和 QA，同岗不重复。搜索其他人不会清除已选标签。

写入身份只认人员主库 ID，不按姓名匹配。新的 PA / QA 选择必须是有工号、状态有效且在职的内部人员。既有离职、待离职或停用人员有状态标记，可以保留或移除；从某岗位移除后不能作为新选择加回，也不能因已占一个岗位而新增到另一个岗位。新子项目复制父项目名单属于新选择，同样校验。保存后的子项目名单独立于父项目。

| 字段 | 写入 | 项目读取 |
| --- | --- | --- |
| `pa_ids` | 人员 ID 数组，省略不变，`[]` 清空 | 当前 PA ID 数组 |
| `qa_lead_ids` | 人员 ID 数组，省略不变，`[]` 清空 | 当前 QA ID 数组 |
| `pa_people` / `qa_lead_people` | 只读，不由客户端提交 | `{id,name,employee_no,status,employment_status}` 数组 |
| `pa_name` / `qa_lead_name` | 只读 | 兼容展示的连接姓名字符串 |
| `deputy_pm_id` / `mentor_pm_id` | 单个 ID，显式 `null` 清空 | 既有单选结构 |

项目更新必须携带当前 `version`；版本冲突返回 409，保留本地输入，明确重新加载后再编辑。前端只提交修改的岗位字段。PA / QA 不接受 `null`、布尔 ID、重复 ID 或越界 ID。普通申请更新与子申请 `project_fields` 使用相同数组字段。申请的 `snapshot` 保留所选 ID、冻结姓名及工号；人员状态是读取时投影，不能据此改写历史事实。

## 权限与历史边界

在细粒度权限模式下，当前 PM 从「项目详情 → 项目人员 → 权限设置」管理本项目的 PA、QA。初始可读内容包括项目资料、试标、产出、周报、验收和招聘进度。除项目基本资料外，这些读取项均可按角色调整。主动加入名单只对已经取得登录资格的人员生效。旧权限模式继续使用原有路径。

- **角色默认** 对当前项目生效。复制其他本人负责项目的默认值后，先查看目标项目的影响成员，再保存。复制范围不含来源项目的个人设置。
- **成员权限** 支持沿用默认、单独开启和单独关闭。可委派的 PA 操作有登记试标通过、登记失败、提交复盘、配置产出表、发起验收、发起招聘。审批仍按相应流程和真实操作人办理。
- **公司授权上限** 由权限中心给 PM 配置「可授权项目成员」操作。可按报价、产值、成本、利润、开票和回款分别授权。PA 初始化采用当前 PM 可授权的金额；QA 默认只读业务进度，金额须在具体成员名下明确开启。项目经营金额与公司现金台账、个人费用明细、原件访问分别校验。
- **人员变化** 在下一次服务器读取或提交时生效。移除成员会收回来自该项目角色的权限和相应个人设置。兼任 PA 和 QA 时合并两个角色的默认值，个人设置覆盖项目默认，公司显式禁止优先。PM 改派后重新按现任 PM 的可授权范围校验。成员权限保存有独立的修订计数，权限调整不会触发周报金额失效。

上线前需应用新增 Django 迁移。管理员可先核对现有项目成员，确认将要开放的业务读取范围和 PM 的可委派项目权限。权限变更历史记录实际操作人、项目和修改前后的设置。

每项金额分别控制页面和接口的直接展示。单一计价项目同时开放精确总产值与计费量时，知道计价公式的人仍可能推算单价。需要保密单价的项目应将这组可见数据一起考虑。

已经保存的申请可以保留后来离职的原 PA / QA 并审核；新增身份仍需在职校验。历史申请 JSON 不批量重写。旧 `pa_id` / `qa_lead_id` 在读取时规范化成数组和人员对象；只有名称、没有 ID 的旧记录保留原文，不能自动关联人员。修改其他业务字段不会清空这类原文；主动选择或清空岗位才写入新值。

## 后续发布与迁移

隔离开发阶段没有执行业务库迁移或部署。正式发布须将后端、生成契约及前端作为同一版本发布；旧客户端标量写入不能与新接口混用。

1. 在受保护的备份中保留数据库、当前运行代码与构建版本，并完成恢复验证。记录旧 PA/QA 明确 FK 的项目与人员 ID、总数及已有权限关联；记录不应包含登录凭证或无关敏感信息。
2. 暂停该服务器的业务 Web 写入与 Celery 消费/调度，避免在迁移中间态运行新旧服务。遵循当前环境实际的 Docker Compose 服务名和现有发布手册。
3. 以新版本执行完整 `python manage.py migrate --noinput` 迁移图。`annotation.0065_project_role_assignments` 创建权威岗位关联并按旧 FK 身份回填、核验每个身份及总数；`0066_remove_scalar_project_roles` 移除旧列。不能只升级到 0065 后恢复业务服务，不能改写已应用迁移。
4. 执行 `python manage.py check` 和 `python manage.py makemigrations --check --dry-run`；核对完整迁移图、回填记录与权限 ID/关联未改变。不得运行 `remove_stale_contenttypes`、重建表、按姓名合并身份或自动授予业务权限。
5. 启动同版本 Web、Worker、调度及前端，使用获准的验收账号验证人员回显、多人保存、重开、清空、兼岗合并和权限拒绝，再恢复正常访问。外部通知失败不得反判已经成功的 ERP 事务失败。

多值关系无法无损还原为旧单列，不能把反向 Migration 当作无损回滚。需回滚时暂停写入，恢复经过验证的整库备份及对应旧代码/构建；新增多选数据的恢复或保留须按事故恢复方案处理。

## 本地验收

静态与组件检查：`pnpm lint`、`pnpm typecheck`、`pnpm test:web`、`pnpm build:web`、`pnpm contracts:check`。契约更改后运行 `pnpm api-client:generate`。

真实后端验收使用 `pnpm test:e2e:project`；可先指定 `project-detail-layout.spec.ts subproject-initiation.spec.ts project-groups.spec.ts`，最终运行全套。仅加载已授权本机测试数据库连接设置，不输出密钥；测试子进程清除继承的 `FEISHU_*` 配置，采用合成集成身份。Runner 创建并迁移自己的随机 `erp_e2e_<uuid>` 数据库，使用避开 4175 的随机本机端口，结束后删除会话材料与精确归属的数据库并验证不存在。禁止将验收指向真实业务库。

## 2026-10-20 实际验收记录

| 实际命令 | 结果 |
| --- | --- |
| `pnpm api-client:generate` | 成功重新生成契约及客户端 |
| `pnpm lint` | 通过，零错误、零警告 |
| `pnpm typecheck` | 通过 |
| `pnpm test:web` | 最终展示修复后 976 项通过，91 个文件，506.38 秒；既有 jsdom 页面导航模拟输出一次 `Not implemented: navigation to another Document`，未造成失败 |
| `pnpm build:web` | 通过；保留既有 Vite 大于 500kB 的 chunk-size 提示 |
| `pnpm contracts:check` | OpenAPI 与 TypeScript 客户端一致 |
| E2E runner/子项目/考勤 fixture 的 Ruff check、format，使用后端配置 | 检查通过，3 个文件格式正确 |
| `pnpm test:e2e:project --mode LEGACY project-workflow.spec.ts` | 修正 PA/QA 数组断言后 3 项通过 |
| `pnpm test:e2e:project --mode GRANULAR project-groups.spec.ts` | 2 项通过，包含普通申请双 PA/双 QA 审批与群成员去重 |
| `pnpm test:e2e:project` | 全套 73 项已执行，首轮 71 通过 / 2 失败；其中 GRANULAR 全套 42 项通过。两个 LEGACY 失败为旧标量断言及月份键入交互，均已修复并复跑 |
| `pnpm test:e2e:project project-workflow.spec.ts output-attendance-workspace.spec.ts subproject-initiation.spec.ts` | 最终修复批次 LEGACY 8 项通过（2.3 分钟）+ GRANULAR 5 项通过（1.6 分钟），命令退出码 0；涵盖原失败文件、月份面板真实选择及数组格式的继承/只读/审批展示 |

新增回归已观察到失败后再修复，包括跨搜索多选标签、角色 PATCH 缺省不变、历史多身份审计、保存/提交重试后的只读显示，以及没有旧 `pa`/`qa_lead` 文本字段的继承预览、只读申请和冻结审批事实。后者还防止显式清空后被旧 `_name` 重新展示。真实 390px 截图确认双 PA/双 QA 标签及工号在弹窗内正常换行。

最终 73 个不同 E2E 场景均已有通过证据，13 项修复批次包含前述场景的复跑，不重复计入总数。所有临时数据库均已由 runner 删除并确认不存在。测试专用 PMO 直接立项场景通过公开 IAM 接口明确授予其独立指定 PM、全量申请读写操作，未改变生产权限或自动转换策略。月份交互修复只改测试选择方式并增加请求/展示月份断言，未改变考勤默认月份或业务规则。

验证全部位于隔离工作区及 runner 自有临时数据库；未迁移业务库、未切换运行服务、未自动授予业务权限，也未提交、推送或部署。详细临时 RED/GREEN 过程另保存在隔离工作区 `.superpowers/sdd/2026-10-20-project-multi-role/task-2-report.md`；本节保留交付后可审计的命令、结果和边界。

### 后端实际结果及边界

后端命令在 `apps/erp-server` 执行，使用 `erp_server.settings.test` 及 `test_mmos_granular_<hash>` 受保护测试库。测试子进程清除继承的 `FEISHU_*` 值并明确使用合成审批配置 `FEISHU_APPROVAL_APP_PROFILE=legacy`；不读取或输出真实集成凭据。`--reuse-db` 专用后端测试库保留供核验，与前述已删除的 E2E runner 随机数据库不同。

| 实际命令 | 结果 |
| --- | --- |
| `uv run pytest --reuse-db --tb=short --junitxml=../../.superpowers/sdd/2026-10-20-project-multi-role/task-1-pytest.xml` | 完整原轮 3915 项：3908 通过、3 失败、4 跳过、0 error；3598.82 秒。不能称作最终完整轮全绿 |
| `uv run pytest tests/test_customer_sequence_history.py --reuse-db --tb=short --durations=5` | 原轮两个失败均为旧全字段断言仍选择已删除的 `pa_id` / `qa_lead_id`；改为保留字段逐项相等及新岗位关联身份核验后，同文件 4 项通过，279.60 秒 |
| `uv run pytest src/modules/annotation/tests/test_subproject_migrations.py --reuse-db --tb=short --durations=3` | 原轮第三个失败为升级后用历史 Model 刷新已删除列；改用当前 Model 读取并保留原数据/权限断言后，同文件 3 项通过，29.79 秒 |
| `uv run ruff check src tests`、`uv run ruff format src tests --check` | 两个 fixture 修复后通过；805 个文件格式正确 |
| `uv run python manage.py check`、`uv run python manage.py makemigrations --check --dry-run` | 在上述专用测试库执行：无问题、无迁移漂移 |

完整原轮的三个失败均已实测复现并只修测试对旧标量列的假设，修后两文件合计 7 项通过；后端生产代码在独立审查通过后未再变动。鉴于整轮约 60 分钟且最终变化仅为 fixture，未再次运行完整后端套件，交付分别保留完整原轮及修复后文件结果。四个跳过项为需显式 runner 的 HR 展示 LEGACY/GRANULAR、HR 执行、同步中心浏览器验收，不计作后端命令已通过的浏览器覆盖。8 条警告为既有 JUnit `record_property` 兼容提示及飞书 SDK 弃用提示。

完整轮最慢测试为模型归属正反迁移 150.095 秒、客户历史 both 分支 135.983 秒、旧验收迁移分支 128.662 秒。后端新增多选、历史离职保留与禁止新加、申请审核、子项目独立、第二 PA 范围与移除失权、QA 不提权、通知去重及批量查询预算均有聚焦通过证据；独立审查两项查询性能问题已修复并复审通过。详情及三份 JUnit 路径记录于 `.superpowers/sdd/2026-10-20-project-multi-role/task-1-report.md`。

### 与 main@5705db7 合流验收

前端保留主线的基础资料独立权限、只提交修改项、签单深链所选页签、普通立项移除手填主项目名称、子项目一次提交、客户删除和 PMO 报价直接确认，同时保留 PA/QA 数组多选、空数组清空、只读工号展示及保存/提交重试基线。子项目无单独保存草稿按钮；主按钮自动保存后提交或直接立项。

- `pnpm test:web`：92 文件、1002 项全部通过，482.54 秒；已含已有双 PA/QA 时只改基础字段不发送角色、一次提交后角色重试和最终只读展示。
- `pnpm lint`、`pnpm typecheck`、`pnpm build:web`、`pnpm contracts:check`：全部通过；构建仍有既有 >500 kB 分包警告（最大 828.66 kB），JSDOM 有既有跨文档导航未实现提示，均无测试失败。
- `pnpm test:e2e:project project-detail-layout.spec.ts subproject-initiation.spec.ts project-groups.spec.ts`：首轮 LEGACY 4 通过/2 个展示旧断言失败，GRANULAR 6 项全通过。失败仅为主线配置标题更名及空角色只读显示 `—`；只修正展示断言，保留 HTTP 数组、审批落项目、群成员去重等断言。
- `pnpm test:e2e:project subproject-initiation.spec.ts project-groups.spec.ts pmo-initiation.spec.ts customer-delete.spec.ts quotation-workflow.spec.ts application-entry.spec.ts`：最终 LEGACY 17 项通过（3.7 分钟）+ GRANULAR 17 项通过（4.3 分钟），命令退出码 0；包括上述失败文件、子项目多选一次提交、PMO 四入口直接立项、客户确认删除、普通父项字段移除、PMO 带/不带签单直接确认报价。连同首轮已通过的项目详情双模式，合计 36 个不同关键场景有通过证据（非整套 E2E 复跑）。四个临时数据库均由 runner 删除并验证不存在。

本次前端合流验证未操作业务数据库、服务或部署，真实 HTTP 测试仍仅使用 runner 自有随机数据库/端口并避开 4175。合流提交和仅 LAN 发布由主任务另行执行，不能将本节测试结果解释为已部署或对业务自动授权。

### 固定叠加 main@48fdd04 的最终 delta 验收

在 `8ce2e44` 上无冲突合并操作原因 1000 字限制与实时计数后，按该固定代码重新验收，未再次追逐其他主线提交，也未因测试修改业务代码。PA/QA 多选和子项目一步立项、保存/提交重试基线保留。

| 实际命令 | 本轮结果 |
| --- | --- |
| `pnpm lint`、`pnpm typecheck` | 均退出 0 |
| `pnpm test:web` | 92 文件、1003 项全部通过，486.49 秒；含新增报价原因计数测试、结算原因计数断言和原有多人/一步提交回归 |
| `pnpm build:web` | 退出 0，8.19 秒；既有最大 828.66 kB、>500 kB 分包警告仍在 |
| `pnpm contracts:check` | 主代理重新生成合流契约后退出 0 |
| `pnpm test:e2e:project application-withdrawal.spec.ts quotation-workflow.spec.ts` | LEGACY 6 项通过（1.4 分钟）+ GRANULAR 6 项通过（1.5 分钟），总命令退出 0 |

真实浏览器验证了撤回及报价处理原因输入 1001 字实际截断为 1000 字、空值/满值实时计数；报价同时直接发送超长原因取得 HTTP 422，再以有效原因正常退回。两个 delta E2E 文件另经独立 TypeScript 编译通过。两套 runner 自有随机数据库均已删除并验证不存在，未使用业务端口或业务库；运行前清除了继承的 `FEISHU_*`，未输出集成凭据。完整 Vitest 仅有既有 JSDOM 跨文档导航未实现提示，无失败。

本节只记录最新前端与两文件双模式 HTTP delta 验证，不声称本轮重跑了后端全量或整套 E2E。后端边界/业务回归、统一合流提交及固定 SHA 的仅 LAN 部署由主任务另记；该前端验收本身未提交、推送或部署。

### 合流后的完整后端发布门禁

在独立 PostgreSQL 18 / Redis 实例中完整收集 222 个测试文件、3968 个用例，按文件保持完整性划分为四组，两个并发执行；每组使用独立测试数据库和 Redis 逻辑库，文件集合不重叠、不遗漏。最终四组 JUnit 合计 **3964 通过、4 跳过、0 失败或错误**。四项跳过仍为必须显式 runner 的 HR / 同步中心浏览器场景。

第一组初次执行为 891 通过 / 1 失败：普通父项清理的迁移测试把目标迁移假定为最新叶节点，合流后没有真正回退到旧图。修正为按 annotation 应用选择旧节点，保留全部原数据断言；整个第一组重新执行，892 项全通过，原失败日志保留。其余三组分别为 1290/891/891 通过，2/1/1 跳过。没有修改生产逻辑来绕过该测试。

新增 `annotation.0067_merge_multi_roles_and_ordinary_fields` 为空合流迁移，连接主线的普通父项字段清理和 PA/QA 关系迁移；不改写已有迁移。Ruff、格式检查（811 个后端文件）、Django check、迁移漂移检查均通过。在线业务备份已在隔离恢复库实际恢复并成功升级，核验 161 张既有表、2 条旧角色关联，历史快照及已有授权不变。正式停写后的最终备份与发布结果另记受限发布目录。
