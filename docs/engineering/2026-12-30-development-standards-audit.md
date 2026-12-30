# MMOS 2.0 开发规范审计与复核

2026-12-30 · **原规范 71 / 100**。优先修正测试环境混用和审批边界，再让多人交接、AI 操作和分级验证有共同入口。本报告记录一次审计，后续执行查 [开发规范索引](../standards/README.md)。表中位置与评分都指修订前。

## 1 范围与取证

- 固定开发树 `codex/develop`，HEAD `70b7654526898433f22e24b5a357a52ea3329e81`，包含审计前已存在的未提交规范、工具、配置与代码。根 AGENTS、根 README 及 11 份规范 Markdown 的联合 SHA-256 为 `8c8cd5b23dca274ae90aef82210b9264a296a70ba9a464df7fe80a05c9e4fe88`（按相对路径排序，依次拼接 UTF-8 正斜杠路径、零字节、原文件字节）。用工作区原始文件独立比对本次变更。
- 另核本地 `main` 的 `b35e01216e4ef554f40ebc346ac6a6567c1a8aa8`。两个提交相差 18 个文件，集中于 HR、项目成员权限及测试。两个提交都不含开发树新增的规范目录。下文关于 `verify:standards`、迁移 Git 对照、拆分路由扫描和 Vitest 必跑检查的描述仅指所审工作区，不能推定主线或远端已启用。
- 盘点 4,727 个已跟踪文件，含 548 个 docs 文件。核对根说明、子目录 README、长期原则、新功能约束、独立审查、交接、三端规范与清单。抽读 ADR、领域、权限、历史数据库设计、运行手册、测试及发布记录。未发现独立 CLAUDE、CONTRIBUTING、下级 AGENTS 或 CODEOWNERS。未逐篇核验历史规划、需求原文和每个页面。
- 沿报价输入与小数精度、HR 成本确认、项目审批候选、CLI 命令、授权缓存、文件发布及飞书事件抽查。核对 React 路由、共享请求、UI 主题、测试收集、Django 路由/服务/ORM/事务/任务、错误与审计、迁移样例、契约导出、Compose/Nginx、锁文件、格式与检查脚本。统计 71 份模块 `*_api.py`、554 份编号迁移、926 个 OpenAPI 路径，仅用于确定抽样范围。
- 架构为 React 19、TypeScript、Vite 和 Ant Design 管理端，经生成客户端调用 Django 5.2 / Ninja 九模块单体。PostgreSQL 18 保存业务事实，Redis 8 辅助缓存、锁和 Celery，附件经 Django Storage。Session 与飞书 SSO 对接，CLI 客户端独立发布。Compose、Gunicorn、Nginx 单机部署。单人可维护的结构仍有价值，多个 worktree 与 PR 历史要求显式协调公共变更。
- 本次审查文档能否指导工作，依据仓内实现、测试和本次给出的项目约定。未查看真实业务记录、目标库、外部回调、运行服务或远程管理设置。未对业务正确性、实际 CI 通过率、人员执行情况、安全性或线上性能打分。

## 2 原规范评分

按权重直接计分，各维度上限合计 100。已有可执行规则及可验证例证得分较高，重要冲突、缺少责任人或无法判断完成与否扣分。分数是工程判断，不能换算为测试覆盖率。未知的远端设置不扣分。

| 维度 | 权重 | 得分 / 上限 | 依据与主要扣分 |
| --- | ---: | ---: | --- |
| 架构合理性 | 15% | 13 / 15 | 模块化单体、写入归属、轻量审批有 ADR 和扫描支持。审批归属遗漏，外部 I/O 未分场景 |
| 编码规范 | 10% | 8 / 10 | 严格类型、Ruff、ESLint、业务实例可用。跨层依赖、资源释放与新增依赖判断分散 |
| 规范完整性 | 10% | 8 / 10 | 三端、迁移与跨端证据齐备。缺通用变更选择、紧急修复和发布交接入口 |
| 规范一致性 | 10% | 6 / 10 | 项目原则与实现大体一致。测试连接、契约范围、旧原型及交付表述互相冲突 |
| 规范可执行性 | 15% | 11 / 15 | 已有真实命令、验收实例和失败路径。入门命令有误用风险，检查范围及例外不清 |
| 多人协作 | 10% | 5 / 10 | 固定审查基线、唯一进度记录有约束。仓内缺并行写入归属、冲突和合并条件 |
| 测试与质量保障 | 10% | 8 / 10 | 真实数据库、分层回归、工具单测与 CI 分流有效。旧入口与实际运行范围不一致 |
| 安全与稳定性 | 10% | 8 / 10 | 授权、审计、回填和补偿具体。测试缓存隔离、回调状态、超时与缓存失效说明不足 |
| AI 辅助开发 | 10% | 4 / 10 | 根规则、独立审查和用户授权有基础。仓内缺开发 Agent 从开工到验收及子任务整合的流程 |
| 合计 | 100% | **71 / 100** | 评分对象包含开发树原有草稿，不是仅对已提交版本评分 |

## 3 问题与处理决定

P0 表示有重大数据损失、安全事故或严重生产故障的具体依据，本次抽样未认定 P0。P1 影响核心流程或可能造成严重协作冲突，P2 影响质量与维护效率，P3 为一般优化。保留项列明放宽现有规则的风险。证据路径相对仓库根，表中 `modules/` 为 `apps/erp-server/src/modules/`，后端 `settings/`、`tests/` 分别相对 `apps/erp-server/src/erp_server/`、`apps/erp-server/`。前端 `src/`、`shared/`、`features/` 指管理端源码。工作流为 `.github/workflows/baseline.yml`，`规范/` 为 `docs/standards/`。处理方式针对文档，代码与配置另列。

| 编号 | 优先级 | 所属规范 | 原有内容 | 存在问题 | 项目证据 | 风险影响 | 优化建议 | 处理方式 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 01 | P1 | 本地测试 | 定向测试加载开发环境后直接 pytest | 与独占资源要求冲突，串行缓存继承配置 | AGENTS 本地基线、docs/local-dev-db.md、settings/test.py 的 xdist 分支、tests/test_cli_auth.py:18 | 清空共享缓存、干扰并行作业 | 分离开发与测试，先核所有权再预检 | 修改 |
| 02 | P1 | 入门与启动 | 复制环境、整栈启动再启宿主服务 | 可覆盖配置、复用默认 Compose 项目，容器启动会迁移 | README 本地启动、deploy/compose/compose.yaml:1,197、compose.dev.yaml | 误写目标库或接错服务 | 只在缺失时创建环境，启动方式互斥，迁移前核对目标 | 合并 |
| 03 | P1 | 审批归属 | 只列定义、实例、任务和动作等 | 漏策略、候选快照与转派 | ADR-0008 决策 2、modules/approval/use_cases/routing.py 的 freeze_project_routing、save_project_reassignment | 把候选误当授权或改写领域状态 | 分开分派、实时核权与领域生效 | 修改 |
| 04 | P1 | 外部集成 | 一切外部副作用都投递 Celery | 未说明受控上传已经同步预留、保存、核权发布 | ADR-0006、modules/integration/use_cases/file_uploads.py 的 store_owned_file | 误删二次核权或留下孤立文件 | 保留提交后异步投递，限明既有文件流程与补偿 | 修改 |
| 05 | P1 | 事件接收 | Nginx 和 Django 固定返回 503 | 网关配置与应用验签处理不同 | deploy/compose/nginx.conf:23、modules/integration/api.py:254、use_cases/approval_inbox.py | 错判接收条件和业务是否生效 | 分网关、验签、入箱和执行核验，不推断现场 | 修改 |
| 06 | P1 | 协作 | 有进度主记录，缺文件写入分配 | 多工作区可同时改契约、迁移或主线 | git worktree list、docs/delivery-and-progress-protocol.md §二 | 覆盖成果、丢迁移或复用过期结论 | 记录起点、单一写入人、串行集成和冲突复验 | 新增 |
| 07 | P1 | 开发 Agent | 主要约束产品内 assistant | 开发授权、禁止伪通过和子任务验收未集中 | AGENTS 的 Assistant 与交付章节、docs/review-quality-rules.md | 越界操作、模拟结果当交付 | 分开运行时助手与开发 Agent，约束委派和交付 | 新增 |
| 08 | P1 | 权限 | 用“组织和薪资权限仍未完成”概括 | 已有分项授权，不能据完成度决定放行 | modules/organization/use_cases/structure.py、modules/payroll/use_cases/payroll_access.py、modules/iam/read_scope.py、modules/assistant/plans.py:155 | 漏测撤权、范围、导出或旧缓存 | 按入口检查授权与缓存，CLI 计划区分委托预确认和逐次确认 | 修改 |
| 09 | P2 | 分层 | 模块 README 仅列 api.py、models.py | 忽略拆分路由、模型包和模块内部用例 | modules/annotation/api.py、models/、tests/architecture/boundary_scan.py | 新文件绕过职责审查 | 保留公开服务，扫描之外核实际调用链和循环依赖 | 修改 |
| 10 | P2 | 领域范围 | 单开发者假设，HR 排除招聘 | 早期范围与现有招聘提报、排班冲突 | docs/domain/scope.md、modules/hr/use_cases/recruitment_requests.py、docs/domain/personnel-scheduling.md | 重建已有能力 | 旧决策注明时间与适用范围，职责表指向当前入口 | 修改 |
| 11 | P2 | 契约 | 仅健康检查，列两项生成物 | 忽略业务 API、CLI 清单和独立 Django 视图 | contracts/openapi/README.md、scripts/check-contracts.mjs、erp_server/urls.py | 漏消费者或误判覆盖 | 删除健康检查限定，列三项产物和非 Ninja 边界 | 删除 |
| 12 | P2 | UI | 报价、验收、开票禁止出现 | 早期原型状态被当作长期限制 | docs/ui-reference/mmos-v2/README.md、src/app/navigation.tsx、AppRoutes.tsx | 错删已有导航 | 移除失效名单，保留原型隔离 | 删除 |
| 13 | P2 | 前端复用 | 共享层边界、缓存优先级笼统 | 旧反向依赖，历史导航与初次进入不同 | shared/api/request.ts:14、shared/navigation/usePersistedState.ts、features/projects/api.ts 的 result | 扩大耦合、恢复已清筛选或误判空响应 | 标明存量例外与请求、返回测试 | 修改 |
| 14 | P2 | 浏览器 | ADR-0007 由 Playwright 验尺寸，README 固定端口 | 后续约定和启动器已变化 | AGENTS 浏览器章节、tests/e2e/run-smoke-e2e.py:19、playwright.project.config.ts:55 | 把自动化当实页验收 | 保留旧决策背景，区分内置浏览器与专项自动化 | 修改 |
| 15 | P2 | CI | 全项通过目标与每次必跑混写 | changes 不执行权限计数，汇总允许跳过 | docs/principles-and-goals.md、scripts/static_checks.py 的 main、baseline.yml 的 ci-result | 汇总成功误报全量 | 标明事件、路径、跳过、证据边界与目标性质 | 修改 |
| 16 | P2 | 检查命令 | README、Taskfile 和手册多套步骤 | 预检、必跑收集、静态范围和报告不同 | Taskfile.yml 的 server:test、web:test、scripts/static_checks.py:542、baseline.yml | 误用快捷命令、重复跑或漏测 | 索引选入口，手册负责前提和真实范围 | 合并 |
| 17 | P2 | 变更管理 | 各端有清单，缺共同选择依据 | 小改与核心变更缺分界，跨端容易漏项 | 规范/common/integration-checklist.md、scripts/test_gate/ci.py | 低风险浪费，高风险不足 | 十类变更按影响取并集，区分开发、交付、发布 | 新增 |
| 18 | P2 | 发布 | 发布办法分散在业务手册 | 未集中描述并发版本变化、紧急修复与回退 | docs/runbooks/system-runtime-status.md、规范/database/migration.md §6 | 旧产物覆盖新版本或回退不兼容 | 复核基线、停止条件、恢复证据和补验 | 新增 |
| 19 | P2 | 工程实现 | 风格、依赖、异常分散 | 缺少公共依赖、超时、限流和大批处理的判据 | .editorconfig、pyproject.toml、modules/integration/feishu/table_client.py | 重复引包、内存峰值和重复重试 | 用实际输入规模、资源与失败证据判断 | 新增 |
| 20 | P2 | 迁移 | 已有 Git、冻结清单与旧库三类验证 | 示例容易被当成所有新迁移的模板 | 规范/database/migration.md、modules/hr/migrations/0077_backfill_hire_date_from_probation_start.py | 误以为示例已指定连接 | 限定示例，保留不可改历史和非空恢复 | 修改 |
| 21 | P2 | 审查 | 交接与审查重复规定复盘，引用五份 HR 文档 | 容易将独立审查流程套到所有修订 | docs/review-quality-rules.md 与 docs/delivery-and-progress-protocol.md | 重复留档或漏当前需求 | 按角色和需求引用，保留独立审查记录要求 | 合并 |
| 22 | P3 | 导航 | ADR 索引漏受控文件等依据，约束词不统一 | 例外来源难查 | docs/adr/README.md、规范/README.md | 历史案例被复制成强制规则 | 补决策导航、四级措辞和单一维护处 | 修改 |
| 23 | P2 | 质量边界 | 禁止新增旧权限、直连飞书、金额浮点中转 | 有历史偏离，静态检查覆盖有限 | 见下节代码证据 | 放宽会扩大维护成本 | 保留原有禁令，另行整改实现 | 保留 |
| 24 | P2 | 流程配置 | 可选保护、PR 质量目标 | 仓内不能证明远端规则或团队阈值 | .github/workflows/baseline.yml、docs/runbooks/test-gate.md 末段 | 擅定审批人数或错误放行 | 建议与已生效约束分列 | 待确认 |

## 4 保留的约束与后续整改

- **保留** 九模块、公开服务、GRANULAR 新代码、Django Migration、真实事务、前端统一组件与契约、内置浏览器、唯一进度记录、四路径验收。现有 UI 24 项、后端和数据库清单已有可操作例证，沿用原编号。避免新增通用 Repository、独立 Agent 服务、按行数拆分或统一所有错误响应。
- **P2 · 代码**　`modules/annotation/use_cases/` 的 `feishu_historical_import.py`、`feishu_historical_output_import.py`、`feishu_historical_weekly_report_import.py` 仍直接访问飞书。后续经 integration 收口，复验来源、分页、超时、重跑与审计。
- **P2 · 前端**　`apps/web-admin/src/shared/api/request.ts`、`shared/components/ControlledFileUpload.tsx` 依赖 `features/projects/api`。后续下移通用请求处理并验证 403、422、取消与下载。`features/payroll/presentation.ts:220` 的 `formatPayItem` 用 Number 并把空值当零。应核实调用方空值契约并以合法边界金额回归，未据此断言发生工资错算。
- **P2 · 工具**　开发树调用 `legacy_retirement_counts()` 得 207 / 74 / 31，对照基线 208 / 74 / 31。复核差值后应单独收紧，建议为新增调用与抬高基线补差异检查。Taskfile 的测试快捷入口宜转用同源 pnpm 检查。建议给仓内其他规范链接、CI 路径例外和典型循环依赖补低噪声检测。均未改代码或配置。
- **需团队决定**　是否远端强制 PR、限制直推、要求 `ci-result`，审批人数、责任人和紧急例外权限，覆盖率是否设阈值、如何度量一次通过率与返工。未核实远端保护或实际审批人数。继续使用已确认的本地工作区策略，不另立分支模型。任何新运行模块、基础设施或架构替换另行决策。

## 5 修订后的十场景复核

按 [变更与交付清单](../standards/common/change-delivery.md) 逐项推演。下表是文档走查，未创建分支、实现功能、发布或演练真实故障。所有场景共用第 2 至 4 节的开工、提交、评审与合并条件。无授权时只交付工作区及证据。

| 场景 | 入口与边界 | 通过依据与异常处理 |
| --- | --- | --- |
| 1 新增普通业务模块 | 从领域职责进入既有服务及页面。确需新 Django 应用才走 ADR，不猜字段建表 | 模块和调用方回归，接口或数据变化追加相应行。边界未定先澄清 |
| 2 修复线上 Bug | 锁定故障版本与触发样例，真实信息脱敏。修根因，不扩大重构范围 | 对照修复前后与相邻路径，按所涉端完整验证。涉及工资等核心逻辑升级到核心行 |
| 3 新 API | 路由、DTO、本模块服务、三项生成物。独立 Django 视图单独识别 | 身份、错误、兼容、契约检查及旧调用方读写。破坏性变化无升级方案不合入 |
| 4 数据库字段 | 确认值域、空值、归属及消费者，新增迁移 | 漂移、空库、受影响非空旧库与对账。恢复不可逆时需可验证的前向修复或备份恢复 |
| 5 公共组件 | 公共包导出、主题、调用页和管理端测试目录 | 核对实际收集、前端全量及受影响视口。旧调用不兼容时协调同步回退 |
| 6 两人并行 | 独立工作区，约定共享路径和集成人，核实 Compose 项目、端口与卷 | 重新读取双方差异，按依赖串行集成并复验，遇版本变化先重定基线 |
| 7 多 Agent | 只读并行，写入范围、公共契约与执行次序明确 | 主 Agent 汇总并核对所有差异与接缝，同文件争用停止并协调，不继承未验证结论 |
| 8 跨模块 PR | 按影响取检查并集。写入经目标公开服务，核对任务、权限与消费者 | 有数据流核非空样例和适用四路径，纯结构用集成断言。版本变化复验 |
| 9 紧急修复 | 从故障版本按授权止损，保留现行检查和审批边界 | 验证恢复、授权、对账与监测。延期非阻断项记录责任和时限，确认两条线均包含修复 |
| 10 新人首次参与 | 根 README → 本地手册 → 变更清单 → 专题。只读或文档工作无需启动服务 | 每个宿主命令显式加载同一开发环境，测试另用专用资源。缺权限、依赖或基线时报告阻塞 |

走查中进一步修正了四处容易误用的说明。Compose 顶层项目名固定，切工作树不能隔离服务。单条命令的环境变量不会传到下一条。纯结构联动不强求无意义的数据库回读。新增模块举证、紧急修复授权和必要检查不随推荐评审方式变为可选。

## 6 交付文件与范围

**审计阶段增量**　共 **23 份 Markdown**，含本报告与协作清单两份新文件。其余 21 份在原内容上修改，其中含审计前尚未跟踪的草稿。24 条处理决定中保留 1、新增 5、修改 12、删除 2、合并 3、待确认 1。删除指失效表述，没有删除文档。

- 入口与协作包括 [AGENTS.md](../../AGENTS.md)、[README.md](../../README.md)、[docs/delivery-and-progress-protocol.md](../../docs/delivery-and-progress-protocol.md)、[docs/principles-and-goals.md](../../docs/principles-and-goals.md)、[docs/review-quality-rules.md](../../docs/review-quality-rules.md)。
- 专题包括 [docs/standards/README.md](../../docs/standards/README.md)、[docs/standards/backend/development.md](../../docs/standards/backend/development.md)、[docs/standards/common/change-delivery.md](../../docs/standards/common/change-delivery.md)、[docs/standards/database/migration.md](../../docs/standards/database/migration.md)、[docs/standards/frontend/development.md](../../docs/standards/frontend/development.md)。
- 模块与契约包括 [apps/erp-server/src/modules/README.md](../../apps/erp-server/src/modules/README.md)、[contracts/openapi/README.md](../../contracts/openapi/README.md)、[docs/domain/README.md](../../docs/domain/README.md)、[docs/domain/scope.md](../../docs/domain/scope.md)。
- 决策与历史说明包括 [docs/adr/0007-frontend-test-performance.md](../../docs/adr/0007-frontend-test-performance.md)、[docs/adr/README.md](../../docs/adr/README.md)、[docs/ui-reference/mmos-v2/README.md](../../docs/ui-reference/mmos-v2/README.md)。
- 环境和检查包括 [docs/local-dev-db.md](../../docs/local-dev-db.md)、[docs/runbooks/ci-pipeline.md](../../docs/runbooks/ci-pipeline.md)、[docs/runbooks/feishu-approval-websocket.md](../../docs/runbooks/feishu-approval-websocket.md)、[docs/runbooks/local-development.md](../../docs/runbooks/local-development.md)、[docs/runbooks/test-gate.md](../../docs/runbooks/test-gate.md)。

**提交范围说明**　为使主线可独立阅读，同时纳入审计前已存在、尚未跟踪的 7 份配套规范和 10 张 SVG 图例。按目标主线校正规范检查、Vitest、路由扫描与迁移对照的说明。开发树的工具增强不随文档提交，仍需按目标版本核实检查能力。

**本地核对**　使用开发树现有工具检查根规则体积、链接和锚点、图例、代码示例、Ruff、服务边界、旧权限计数及 ESLint。另按开工快照检查本次增量，核对根脚本、文档表格、风险行与链接。直接调用 `scripts/test_gate/ci.py` 的纯函数复核路径，普通 Markdown 与带 TSX 的 UI 规范、文档数据、代码、契约、部署路径分别触发不同范围。仅以本次变更路径模拟 PR 时无业务任务命中。现有未提交的脚本、配置和代码若一并提交会改变这一结果。

**未验证**　未运行应用、连接数据库、执行 Pytest / Vitest 业务回归、浏览器验收、部署、镜像构建或远端 CI。未验证外部文档、实际审批要求与共享环境。上述场景走查和静态检查不能作为业务验收或发布放行结论。
