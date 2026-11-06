# 运行状态页：阶段 0 基线与阶段 1 交付记录

日期：2026-11-06（Asia/Shanghai）。本记录区分已观察事实与尚未验证事项。

## 阶段 0 只读核对

实施基线为 main `90884f922c4406b44b5342a9c4010b527fbaccc1`，隔离分支为 `codex/system-runtime-status-20261106`。主目录中的既有设计稿及 `draft_70c5253c_folder/` 保留，未操作其中业务文件。

本次观察时间约为 14:46–14:50；状态是时间点证据，不代表后续持续健康。

| 核对项 | 观察事实 | 能证明的范围 |
| --- | --- | --- |
| 主线提交 | 90884f92，包含金额范围转换修复 | 代码基线，不单独证明浏览器当前已加载版本 |
| 局域网前端 | 192.168.109.15:4175，从实际 main 工作区运行 Vite 开发服务 | 当前启动方式是开发服务；本轮未切换 |
| 其他本地监听 | 127.0.0.1:4185、8085、8092 | 存在前端/后端进程；未修改 |
| 正式入口健康 | /health/ready 返回 status=ok，database=ok，cache=ok | 该次基础依赖检查通过，不等于所有业务任务成功 |
| 项目 Worker / Beat | 镜像 mmos-project-jobs:permissions-90884f92-20261106，Docker healthy | 该次进程状态 |
| 项目 Worker 心跳 | ready=true；revision=90884f922c4406b44b5342a9c4010b527fbaccc1；timestamp=2026-11-06T06:50:25.745654+00:00 | 与配置版本 20261104-project-app-1 一起核对，未输出密钥 |
| 项目 Beat 心跳 | ready=true；同上 revision/config_version；timestamp=2026-11-06T06:50:06.750563+00:00 | 项目后台与调度版本一致 |
| 人事/财务任务 | 对应 Docker 进程正在运行，同一发布镜像 | 未以项目心跳替代这些独立任务的业务验收 |
| 数据库权限模式 | GRANULAR | 使用现有细粒度权限模式 |
| 权限细分转换 | permission_refinements_v1 回执存在 | 已执行转换；本轮不重复转换 |
| 业务库迁移 | 针对运行镜像的完整 MigrationExecutor plan 数量为 0 | 当前镜像无待执行迁移，不代表本功能新增迁移已应用 |

所有业务库检查通过现有 Worker 的只读 Django 查询完成，未输出人员、凭据或业务记录。未运行迁移、授权转换、任务重试或服务重启。

## 测试基线

初始导航测试：`pnpm --filter @mmos/web-admin exec vitest run src/app/navigation.test.tsx`，33 通过、1 失败。失败用例为外部人员导航：合成账号只授予 annotation.view_project，缺少主线最近独立化后必需的 annotation.view_external_people。生产导航已检查两项权限，不能为了旧夹具放宽访问。后续导航任务会将夹具调整为明确授权，并保留缺少独立授权时隐藏的断言。

真实 PM、PMO、财务及受限人员的页面访问未使用其身份实际验收，不将超级管理员或健康端点成功视为这些业务验收通过。开发回归使用隔离 PostgreSQL 18、Redis 8 和合成身份；正式发布前仍需普通账号验收。

## 阶段 1 验证记录

本轮已完成只读运行状态接口及页面、独立权限、构建版本标识和三个任务表的查询索引。变更保留在隔离分支，未提交、合并、推送或发布。当前业务服务没有应用本轮新增迁移。

| 验证 | 结果与范围 |
| --- | --- |
| 后端最终隔离验收 | 76/76 通过；包含状态接口、IAM 授权、既有产出健康检查及新增一致性测试。使用独立 PG18/Redis8，preflight、Django check、迁移漂移检查、完整迁移和清理通过 |
| 历史任务查询性能 | 每个任务模型构造 4096 条合成历史记录，检查实际 SQL 的外层过滤、物理索引和 EXPLAIN ANALYZE 计划；三张表均使用对应索引，无强制 planner 开关 |
| 前端首轮定向与应用集成 | 9 个文件、182 项通过，涵盖页面、版本元数据、Docker 标记命令、导航、面包屑、路由和 App |
| 一致性修正后的前端 | 状态模块 28 项通过；类型、ESLint、生产构建通过。与上一行存在重叠，不相加为总数 |
| 浏览器 | 最终 3/3 通过，合成 API、1440px 桌面及 375px 窄屏；验证只读、版本不一致、未知/未接入、直接越权访问和 403 后清除旧资料；已检查截图 |
| 共享静态检查 | 最终 pnpm verify:static 通过：1380 个后端 Python 文件及共享工具/e2e Python 范围、UI 和管理端 ESLint |
| 类型与契约 | pnpm typecheck、contracts:check 通过；OpenAPI 与生成客户端一致 |
| 工具测试 | verify:test-tools 69 项通过；锁定的 Lark SDK 仍输出弃用/事件循环警告，未通过关闭规则隐藏 |
| 构建与 Compose | 前端构建通过，编译进 JS 的版本对象与 runtime-version.json 一致且标记 dirty；后端镜像标记命令 10 项可执行测试通过；未设置发布标识时 Compose config 仍通过，应用镜像构建时要求标识 |

后端为保留测试入口的干净源码保护而使用专用验证快照，未改写测试门禁。最终快照 `76887d280e8e3aec0c1854f8c8332d3092f13532`，记录为 `D:/work/mmos-runtime-validation-20261106/scratch/test-results/backend-6c62301e15ba/summary.json`。所有覆盖的 Python 源码与开发工作区做 SHA-256 对照；快照提交只属于测试资料，不属于功能分支提交。

## 审查修正

- 修正任务统计全历史扫描：在聚合外层限制当前排队/运行任务与近 24 小时终态，新增状态/完成时间复合索引。独立复查通过。
- 修正“未知组件掩盖已确认配置差异”：可信组件已确认的差异与未知原因同时保留。
- 修正“过期心跳被当成当前版本差异”：非就绪组件版本只保留作历史观测展示，不参与当前差异断言。两项一致性修正经定向回归和独立复查通过，无剩余本次功能的重要审查问题。

## 已确认的主线基线失败

补充运行 `src/features/settlement/GranularSettlement.test.tsx`，当前分支 48 通过、2 失败。随后从干净 `90884f92` 导出独立前端基线目录 `D:/work/mmos-runtime-ui-baseline-20261106`，离线安装锁定依赖，仅运行对应两项，复现相同断言失败：

- keeps lifecycle details read-only despite an UPDATE_PLAN capability and stale object action（第 86 行）。
- does not expose manual start on a project with no edit or finance permission（第 242 行）。

两项均预期只请求项目详情，实际还请求了子项目列表 `/projects/{project_id}/children`。本轮未修改结算或项目详情业务实现，也未放宽断言掩盖失败。此为主线已存在的测试失败，留待独立核对其业务预期。

## 验证限制及交付状态

未完成全量 ERP 测试、完整远端 CI、完整 Docker 镜像构建或真实普通人员业务验收，不能声明全量测试通过。前端构建仍有既有的大包体积警告。

本页首批监测项目与出勤任务；人事/财务显示未接入。运行状态权限不自动授予业务读取权，任务详情仍通过原业务页面与权限进入。新 IAM 权限迁移与任务索引迁移需要后续安排发布，正常 AddIndex 可能产生写入等待。

阶段 2–5（统一业务页面、对象权限诊断、指定项目和部门范围）尚未实施。项目独立归属部门的已确认原则保持在总体设计中。
