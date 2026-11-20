# revision7 开发与本地验证记录

> 2026-11-17 更正：签单由 PMO 独立跟进，不阻塞报价或项目启动。本文历史签单前置描述不再适用；当前规则见 `docs/runbooks/project-signing-pmo.md`。启动只要求报价成功、有效管理文档与产出配置。

开发基线：`7e234e45cf2e78dac08a98392f78825dda3d8200`。实现位于隔离分支 `codex/project-flow-rev7`；本记录不代表已经提交、推送或发布。实施日期 2026-10-23。真实业务库、现有局域网服务和线上服务均未被本次测试修改。

最终源码清单（排除文档及本地过程记录）1461 个文件，SHA256：`9fa4a3e2eae3f19284ef7082864a321104d30ffda51a4492cfa45801517d892e`。冻结后仅七个后端测试文件发生上述适配/清理修正，生产代码未再修改。专用 PostgreSQL/Redis 测试容器在验证结束后已停止。

## 需求范围

T00—T05、T07—T09 已实现并经过独立代码复核，T10 本地开发验收已完成。T06 按用户决定暂缓，参见 [预留接入边界](project-incentive-integration.md)。发布、存量真实数据迁移及指定提交的远端 CI 尚未执行。

## 原文验收案例与回归入口

下表给出长期保留的自动化测试。多个测试文件共同覆盖一个业务案例，表内不把单元/API 验证称为真实浏览器验证。

| 案例 | 核查结果 | 主要测试入口（仓库相对路径） |
| --- | --- | --- |
| 01—03 | PM 唯一承接、上下架、普通立项独立审批、保留锁定和历史 | apps/erp-server/tests/test_requirement_flow_revision7.py |
| 04 | PM/PMO 子项目分支、指定 PM、可后补最终报价、权限变更与旧单兼容 | apps/erp-server/src/modules/annotation/tests/test_rev7_subprojects.py；test_rev7_deferred_quotation.py |
| 05—06 | 失败原因、责任方及复盘分次保存；事项幂等与故障修复 | apps/erp-server/tests/test_rev7_trial_review.py |
| 07—10 | PMO 最终报价、待启动、两份资料任意顺序、签单与启动唯一性 | apps/erp-server/tests/test_rev7_quotation.py；test_rev7_startup.py |
| 11—12 | 用户明确暂缓，未伪造审批源或同步结果 | project-incentive-integration.md |
| 13—16 | 暂停/维护、通知失败、月度时点、有效业务日期及严格超过 7 天 | apps/erp-server/tests/test_rev7_maintenance.py |
| 17 | 新产出恢复、零空负值/同日/未来日期、终态和并发保护 | apps/erp-server/src/modules/annotation/tests/test_rev7_output_recovery.py |
| 18—20 | 新建资格与原申请处理资格分开，最终审批立即结束 | apps/erp-server/tests/test_rev7_acceptance.py；test_rev7_cross_flow.py |
| 21—22 | 同客户不可变组、原审批保留、全组权限与事务、投递异常修复 | apps/erp-server/tests/test_acceptance_groups.py |
| 23 | 单一发票头、多项目分项、零额成员、回款/冲销及后续价格更正 | apps/erp-server/tests/test_rev7_group_invoices.py |
| 24 | 实际权限/范围、撤销权限、重放/并发、精确文件授权 | 上述测试及既有权限、受控文件、报价和财务回归文件 |

前端长期回归包括 ProjectStartup、ProjectMaintenance、TrialOverview、SubprojectRevision7、AcceptanceGroups、AcceptanceGroupDetail、GroupInvoiceEditor、ProjectWorkItems、ProjectList 等测试；真实 HTTP/Chromium 场景入口为 `tests/e2e/project-specs/revision7-flow.spec.ts`。

## 集成审查

各任务经过实现及独立复核。整分支最后一轮复核发现并修复三处跨流程问题：

1. 最终验收结束时完成失去操作意义的月度/无产出提醒，追加状态历史依据；原审批、财务事项继续保留。
2. “待启动、阶段交付、最终交付”接入后端执行阶段统计/筛选及前端项目状态选项。
3. 新流程中报价后尚未补齐的必需签单显示“待确认”；旧单未知历史及已确认结果保持原语义。

复核使用最初失败的 5 个后端探针，修复后 5/5 通过；ProjectList 11/11 通过。永久回归位于 `test_rev7_cross_flow.py` 和 ProjectList 测试。最后补跑的验收、合并组、旧交付结项、签单及跨流程组合 114/114 通过。独立整分支复核最终通过。

真实浏览器另发现双资料表单重复输入 ID、组详情缺少面包屑，两处均修复；独立 UI 回归 49/49 通过，Chromium 再验证也通过。未通过修改定位器绕开表单标签错误。

## 真实 HTTP / Chromium

使用现有安全 runner 的 `PROJECT_E2E_FLOW_REVISION=7` 模式，每轮随机专属数据库、合成登录态、随机本地端口；测试前置通过公开 API 建立，实际上传合成 PNG，关键动作由浏览器点击。默认历史流程测试仍为 revision1，不混用历史审批策略分区。

LEGACY **5/5 通过**；GRANULAR **5/5 通过**。覆盖普通申请、试标成功、PMO 报价、双链接自动启动；需签单项目最后补签启动；PM 子项目独立审核与 PMO 指定其他 PM 的有价/无价分支；失败复盘分次填写；同客户跨项目合并审批和一张发票。

浏览器实测开票 150.35 元 = 项目分项 100.25 元 + 50.10 元，最终验收通过立即 CLOSED，之后开票仍保持 CLOSED。新版启动标签关联及两类组详情面包屑已验证。390px 窄屏启动页面无水平溢出。

GRANULAR 的签单用已配置的独立报价审核人完成；报价作者缺少免审权限时表单正确隐藏，未通过额外授予免审来掩盖权限规则。测试结束后各轮随机数据库验证删除，现有 4175/8080 服务未被启动、停止或替换。

## 迁移及恢复演练

在专用 PostgreSQL 18 容器、两个随机 UUID 命名的新数据库中演练，先确认库不存在并记录所有权，最后仅移除这两个本任务创建的库。未连接实际业务数据库。

从开发基线完整迁移图（annotation 0072）创建合成存量数据，再执行全部新增迁移到 0079，核对 **24 个模型/关联表中的 850 行原始记录**。比较原 ID 及全部原字段，包括 Permission/ContentType、项目来源、审批实例/任务/动作、不可变验收事件、文件关联、发票/分项/应收/回款。

结果：原始字段及关联完全保留；旧需求、申请、项目均为 flow_revision=1；原首次启动未知仍为空；旧发票仍关联原项目且 group_id 为空；不制造验收组。

随后通过 `pg_dump -Fc` 备份基线、`pg_restore` 恢复到第二个空库，再完整升级并重复上述核对，结果相同。两次 Django check、迁移漂移检查以及重复只读盘点一致性检查均通过。此次验证的是数据库恢复和文件关联保留，未声称执行真实 TOS 文件备份恢复。

## 本地门禁记录

| 检查 | 状态 |
| --- | --- |
| 定向 API、权限、并发、财务及前端回归 | 各工作包通过；最终全量结果另列 |
| pnpm verify:static | 最终稳定代码检查通过（Ruff/format/ESLint） |
| pnpm typecheck | 已通过 |
| pnpm build:web | 已通过；仍有既有大包体积提示 |
| pnpm contracts:check | 已通过，OpenAPI 与生成客户端一致 |
| Django check / makemigrations --check --dry-run | 升级及恢复副本均通过 |
| 全量后端 Pytest | 原始全量：4671 通过、10 失败、5 跳过，5502.24 秒；10 项测试适配问题修复后，最终组合 228/228 通过，175.88 秒 |
| 全量前端 Vitest | 稳定代码最终轮：109 个文件、1164 项全部通过，549.12 秒 |
| E2E runner safety | 已通过 24 项，包含新版/历史用例收集隔离 |
| pnpm verify:test-tools | 21 项通过 |
| 真实 Chromium | LEGACY 5/5；GRANULAR 5/5 通过 |
| 指定提交的完整远端 CI | 未执行 |

全量后端命令：`uv run --frozen --project apps/erp-server pytest apps/erp-server --create-db`。使用任务专用数据库、Redis、锁定 Python 依赖。测试中事务清理会删除仅由 migration 初始化的权限行，因此重新运行涉及这些行的完整组合时从干净测试库开始，不通过生产授权或放宽断言掩盖。

旧测试 `test_project_notifications.py` 的模拟源 headers 为空，不满足开发基线已有“日期/工号”校验；已仅修正测试夹具为真实必需列，未放宽生产校验。新增生命周期命令幂等字段遵循生成客户端契约：revision7 使用稳定请求键，旧流程传递 DTO 的空字符串默认值，不改变旧流程行为；旧精确请求断言同步该默认字段。

全量后端执行中发现旧 `test_project_v1.py` 将新增只读字段 `flow_revision/can_relist` 从 GET 响应直接回传 PATCH，被严格 DTO 正确拒绝。已修正该测试的编辑字段集合，并新增伪造两字段必须返回 422 的断言；生产校验未放宽。项目基础和新版需求组合 **79/79 通过**。该组合的线程测试清理暴露两条健康连接未关闭；将线程 finally 中的过期连接清理改为关闭线程全部连接后，LEGACY/GRANULAR 两项并发用例 **2/2 通过且无清理警告**。

补充诊断中的组织写范围与历史模型归属迁移 **29/29 通过**；该批不属于 revision7 的生产修改。最后变动仅为上述测试数据及清理逻辑，功能代码保持已审查版本。

原始全量的另外九项失败及处理：

- 三项历史迁移测试：组成员测试同时指定依赖新版的 annotation 最新节点和 integration 旧节点，导致同一计划既前进又回退；普通项目名测试在 0065 结构上用最新模型查询 0073 字段；空库子进程没有设置 cwd。改为逐步迁移明确目标并使用返回的实际 `ProjectState.apps`，子进程明确进入后端目录。三项复验 **3/3 通过**，122.70 秒，原数据保留、反向拒绝和无默认授权断言均保留。
- 五项模型字段契约测试：旧新增字段清单未纳入本次 flow_revision、first_started_at、responsibility，以及基线已经存在的客户财务三字段。只登记获批字段，并增加六组与 0070/0073/0074 AddField 完整序列化一致的断言，继续核对类型、默认值和空值规则；原 ownership_baseline.json、旧字段及历史迁移哈希不变。
- 一项状态枚举测试：加入已批准的待启动/阶段交付/最终交付；保持旧 17 状态及旧转换图精确约束，禁止从旧通用入口跳入或跳出三个新状态。字段与状态组合 **146/146 通过**，追加双端保护后状态 **5/5 通过**。

这些测试修复已独立审查通过。没有修改历史迁移、关闭校验或把失败用例改为跳过。前两项历史迁移测试是新增迁移图暴露的潜在假设问题，不能据此声称基线当时已失败；工作目录依赖和客户字段清单遗漏在基线已有。

原始全量的五项跳过为：LEGACY 模式不适用的 assigned scope 一项；需显式运行器的人事显示两项、人事执行一项、同步中心浏览器一项。这四项历史浏览器场景未在本次单独运行；本次项目新流程已独立通过两种权限模式的真实 Chromium 验证。九条警告来自现有 SDK 弃用/转义提示及 JUnit2 与性能测试 record_property 的兼容提示。

修复后的最终组合 **228/228 通过**，175.88 秒。通过比对原始与复验 JUnit，确认覆盖所有十个原失败节点及相邻的项目、需求、模型契约用例（状态用例有明确重命名）；没有尚未处理的失败项。该证据与此前全量、114 项最终业务集成回归共同记录；没有将原始非绿色全量结果改写为一次完整绿色运行。最后再次执行全仓 Ruff/格式/ESLint 通过，未重复运行耗时 91 分钟的完整后端命令。

## 发布前权限核对

真实浏览器测试显示：已有角色转换不能代替新动作的明确授权。应在发布副本按实际角色配置逐项核对，再用 PM、PMO、财务各自账号验收。不得为了按钮可见自动扩大所有用户权限。

- PM：本人项目查看及 `annotation.edit_project_basics=self`，用于本人双资料提交和交付/月度维护；暂停/恢复、试标、验收仍需对应动作权限。
- PMO：直接立项资格、`annotation.assign_application_pm=all` 及 `view_application/edit_application=all`，另需具体项目范围内的子项目创建、报价读写及审批权限；不能仅配置角色显示名。
- 财务：审批组所有成员的项目查看、发票查看/创建及对应回款操作范围；仅能看部分项目时不能打开整组财务数据。

浏览器合成账号通过系统公开授权 API 补齐上述测试前置，不修改真实用户授权。权限缺失时服务拒绝操作，页面按能力投影隐藏或禁用入口。
