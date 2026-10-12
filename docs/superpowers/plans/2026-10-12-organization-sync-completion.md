# 组织同步剩余七步执行计划

> 执行技能：writing-plans / executing-plans。按步骤串行规划、TDD、验证、分批提交；不把代码、mock、真实集成和原库发布混写为完成。

**目标：** 依次完成既有组织同步方案的七个交付门槛。
**架构：** 沿用九模块 Django 单体；目录写入调用 HR/organization/IAM 公开服务，外部请求位于 integration，事务后投递 Celery。
**技术栈：** React/TypeScript/Ant Design、Django 5.2、PostgreSQL 18、Redis/Celery；现有测试与生成客户端。
**设计依据：** `../specs/2026-10-10-organization-personnel-sync-design.md`、`2026-10-10-organization-personnel-sync.md`、升级说明第 24 节。

## 本次边界和已确认条件

- 公司唯一：重庆沐晨人工智能科技有限公司，不增加多租户或多公司入口。
- 离职日期是最后工作日；有效结束边界为次日 00:00 Asia/Shanghai，不依赖事件到达时间。
- 当前没有真实回写测试对象/机器人接收人，也没有公网 HTTPS 回调。真实第 4～6 步验收受阻；本地和 mock 可以验证代码，但外部写和回调不开放。
- Encrypt Key、Verification Token 必须与飞书后台匹配。本地生成或测试夹具不能替代平台配置；不打印或提交凭证。
- 本次获得最终推送/合并及原库升级请求，但必须先通过测试、备份恢复、显式 ID 清单核对及完整迁移图。缺失任职或冲突不猜测回填，不用 fake/删除业务记录解决。
- 先在现有隔离工作树对齐 main，不提前修改 main 或 4175。新功能不开独立微服务、BPMN、Agent 运行时或另一套 batch/inbox。

## 准备门槛

- [x] 核对隔离分支和主线差异；八个主线提交需要对齐。
- [x] 保留两个 Beat 任务，合并文档采用当前单公司设计和实际进展；原历史规划仍有 Git 来源。
- [x] 新增 annotation 合并迁移，连接两条 0046，不改写历史迁移。
- [x] 重新导出契约；旧无配置请求先明确失败，不制造占位配置或关闭类型检查。
- [x] 后端与前端对齐专项通过后提交准备变更：310 项后端、93 项前端，对齐提交 a88ee0d。

## 第 1 步：批次确认、业务 Worker、唯一权威切换

### 规划与边界

公开接口为 `confirm_directory_import(actor, batch_id, payload)`、`execute_directory_import(batch_id)`；保留同一批次 URL，旧 schema=1 确认仍拒绝。请求要求 expected_version、preview_digest、idempotency_key，不接收人员快照或自报目标。

新增 `integration/models/directory_execution.py` 定义技术确认凭证及逐项执行证据，不增加重复人员/组织/批次主库。初始确认 hash 和版本不可因执行变化被覆盖；进度检查点单独存配置版本、授权修订、主库指纹和 Worker 租约。业务状态仍在 batch/item。执行顺序部门→职位→人员；每项一个短事务，结构锁下重新校验确认、作用域、旧值和有效任职。实际 HR 写使用 `hr.services.import_directory_person`；组织写使用 `save_department/update_department/save_position/update_position`；映射使用拥有模块的公开绑定服务。不直接 save 其他模块 Model。

执行自身推进主库/映射/授权版本后，在同一事务记录新检查点；外部人工变更或撤权不自动追认。两个 Worker 用批次锁/租约竞争，旧租约不能推进；本地数据库操作失败整体回滚，不把半成品当成功。成功项与回执不重写。INITIAL 批次必须有实际变更成功且全部确认项结束，才在配置锁下唯一切换 ERP。零项、失败和部分失败不能切换。

**文件：** 新增 `integration/models/directory_execution.py`、`use_cases/directory_confirmation.py`、`directory_execution.py`、`directory_commands.py`、`tests/test_directory_confirmation.py`、`test_directory_execution.py`；修改 models 导出、services、tasks、dto/api、状态和审计白名单。迁移用实际下一序号，不预改已应用文件。

- [x] 先写失败测试：确认不写业务、重复确认、权限缺失/撤回、过期摘要、无处理项、旧协议拒绝；并发确认已补回归。
- [x] 实现锁内确认凭证和原子审计；on_commit 投递，队列失败留可恢复错误，不伪装业务失败或成功；Broker 请求不持锁。
- [x] 先写 Worker 失败测试：两项导入自身改版不使第二项误过期、外部变化阻断、失败回滚、重复 Worker、成功项幂等、部分失败不切权威。
- [x] 接公开领域命令、逐项结果和有限恢复；保留无可见人员不离职、不开账号的断言。失败批次可显式取消，不撤销已成功业务；关闭导入开关仍可取消。
- [x] 权限仅在真实 HTTP 调用者与测试交付后标 integrated；preflight 如实反映能力，执行开关默认关闭。
- [x] Ruff、Pytest、Django/迁移漂移、生成契约/客户端通过；升级说明第 25 节已更新，本批单独提交。

## 第 2 步：独立账号开通确认

**规划：** 单独 accounts 请求及审计；只针对成功导入/明确映射的有效内部人员和当前任职，权限 `iam.provision_directory_accounts` 与读取范围相交。预览 hash 绑定稳定身份和当前版本；通过 IAM 公开服务维护 LoginGrant/User/Identity/Link，拒绝抢占、系统主体、离职和缺号，不按姓名/邮箱匹配。默认不授予 PMO、超级管理员或额外业务角色。

**文件：** `iam/use_cases/directory_accounts.py/services.py/types.py`、`integration/use_cases/directory_accounts.py/dto/services/api.py`、`tests/test_directory_account_confirmation.py`、必要新增回执迁移。

### 本批具体协议（实施前规划）

- `POST /batches/{id}/accounts/preview` 接收明确人员 ID 列表，最多 100 项；只允许本批已成功导入或本批明确映射且一致的人员。输出可开通/已开通/冲突及安全摘要，不接收客户端工号或外部身份。
- `POST /batches/{id}/accounts` 接收同一 ID 列表、expected_version、预览摘要和幂等键。即时核对任职、身份、配置、作用域；调用 IAM 公开的单人开通命令。全批账号操作在短本地事务中执行，无外部调用；失败回滚本次新账号，不回滚人员导入。
- IAM 单人命令必须自行核对稳定映射、公司、当前主任职、员工编号和精确独立权限；不能只信任 integration 已检查。已有停用账号不能自动启用，已有绑定不能接管；新账号无可用密码、staff/superuser 或默认额外角色。
- 同一 actor+幂等键保留技术确认回执，账号结果与导入状态分开。重复确认仍重新鉴权，不把当前修改后的数据覆盖回初始状态。
- 独立账号开关默认关闭；旧 raw-records 账号入口不能在 GRANULAR 模式绕开独立确认。

- [x] 先测试导入不自动开通、缺独立权限、身份冲突、停用/撤权、重复确认和跨租户拒绝。
- [x] 增加账户准备查询、确认凭证和逐项 IAM 调用；事务/幂等及结果范围一致；全选已开通项不产生新确认。
- [x] 生成契约、执行 IAM/SSO 与权限回归，再分批提交。原库及真实飞书 SSO 验收仍待后续部署。

## 第 3 步：统一同步中心与后端联通

**规划：** 替换当前 `/directory-sync` 组件，不保留旧 JSON 编辑表单。配置、批次、明细、映射、决策、确认、账号结果分别呈现；统计只取后端范围结果。读取/确认/账号权限各自控制；409 要求重新预览，不自动覆盖用户输入。使用生成客户端、统一列表组件和 EnumTag。

**文件：** `features/organization-sync/{api,SyncCenterPage,SyncBatchDetail,MappingEditor,SyncItemTable}.tsx/ts`、现有路由/导航、配置查询 DTO/服务、组件测试、owned-db E2E 种子及 `organization-sync.spec.ts`。

### 本批具体规划（实施前）

- 保留 `/directory-sync` 路径，名称改为“飞书同步中心”，导航只认 `integration.view_sync` 粒度读取，不借旧 broad manage 标志开放。
- 使用现有白底列表区、紫色主操作 #6250d7、布局底色 #f7f8fc、正文 #454c5d、边线 #e2e5ec、Inter/中文系统字体；不引入新字体、配色或装饰动效。状态始终含文字，不只用颜色。
- 顶部配置选择及“生成目录预览”；下方批次列表→批次详情，详情分为差异、映射、独立账号。明细服务端分页/搜索；批次执行期间短轮询自动更新，已完成后停止，不新增手动刷新业务按钮。
- 决策保存后清除旧准备结果；配置/人员/权限变化或 409 清除确认摘要并提示重新预览，不自动重放确认。401/403/404 清除页面数据并停止轮询。
- 新增安全配置查询和映射目标版本投影，不提供秘钥编辑。账号选择只允许本批明确目标，预览和确认独立，结果显示新增账号/身份/关联数量。
- 后端联通采用 pytest 拥有的随机 PostgreSQL + LiveServer、独立 Vite 随机端口及 Playwright。模拟飞书 HTTP，不改 4175、不创建通用测试登录入口；真实 Broker/外部平台验收另记，不称完整生产集成。

- [x] Vitest 覆盖范围、冲突禁确认、撤权/409、独立账号权限及异步终态更新；空项不能确认由后端测试保证。
- [x] 页面接真实批次/映射接口，去除旧协议发起/编辑/账号写调用。
- [x] 随机端口和 owned PostgreSQL 做真实 HTTP 闭环；飞书 HTTP、缓存、队列为测试替身，不称真实飞书/Redis/Broker 验收。
- [x] lint、强制 TypeScript 构建、34 项 Vitest、build、契约通过；真实 HTTP Playwright 闭环 1 项通过，后端专项 315 项通过。原库未升级。

## 第 4 步：审批安全和 HR 生效

**规划：** 官方文档/测试向量核验算法后，建立验签解密→可信 envelope→scoped Inbox→当前实例详情→明确映射→受限主体→HR 的唯一链路。事件与实例业务幂等分开；未来等待生效、过去人工核查、已生效反审需补偿。离职结束主任职并经 IAM 撤权，项目交接不延迟撤权。

**文件：** `integration/feishu/event_verifier.py/approval_client.py`、`use_cases/approval_processing.py`、Inbox 新迁移；HR 异动/历史结构、新生效服务；IAM 撤权公开服务、任务/Beat、测试向量与真实 HTTP 测试。依赖增加经确认后同步 uv.lock。

- [ ] 官方算法和支持事件类型核验，错误签名、租户/app、时间窗、重放、正文超限必须零入库。
- [ ] 详情仅 APPROVED 可生效，ID 经显式映射，受限主体没有交互登录或超级权限。
- [ ] 转正编号不变、调岗同一任职服务、离职次日 00:00 撤权及 Session 真实拒绝。
- [ ] 本地安全测试和回归；平台一致密钥/可访问接入地址及真实审批未齐时保持 503，记录真实验收未完成。
- [ ] 生成契约、迁移测试、分批提交。

## 第 5 步：受控回写与对账

**规划：** 官方确认支持的字段才进入白名单；新 batch OUTBOUND 保存准确前后证据。确认绑定真实用户和版本，事务外请求、短事务租约领取/落账；先核对外部 before，再发送，超时 UNKNOWN_RESULT 先查结果。仅网络/429/5xx 最多三次自动重试，权限或业务冲突停止；人工重试再次鉴权/对账。外部失败不撤销正确 ERP 数据。

**文件：** `integration/feishu/writeback_client.py`、`dto/writeback.py`、`use_cases/writeback_preview.py/writeback_execution.py`、tasks/API、同步中心回写页及测试。

- [ ] 先测试预览零写、撤权、外部人工改值、过期租约、两 Worker、超时对账和重试上限。
- [ ] 不回写工号、工资/证件/银行卡，不新建飞书账号、不删除部门或自动停用人员。
- [ ] mock 验证后仅使用用户指定测试对象真实灰度；当前暂无对象，writeback_enabled 保持 false。
- [ ] 回归、契约、分批提交；真实写入未验收不能标完成。

## 第 6 步：机器人与真实飞书验收

**规划：** 查询/ERP 链接优先；卡片确认绑定已绑定用户、tenant、batch、version、action 和短期单次令牌，即时重新鉴权。机器人不能借 app 权限执行管理员业务，消息不含原始敏感人员响应。

**文件：** `integration/feishu/bot_client.py`、`use_cases/organization_bot.py`、受控卡片入口/技术令牌迁移及 `tests/test_organization_bot.py`。

- [ ] 先验证停用/未绑定用户、类型错配、过期/重放/他人卡片、版本变化与只有读取权限。
- [ ] 基础通知失败留痕但不判 ERP 事务失败，不引入 Agent 模型运行时。
- [ ] 真实验收分别记录通讯录、审批、回写、机器人；当前未指定接收人/群，禁止随意发消息或建测试群。
- [ ] 回归后分批提交；真实权限/对象齐备前记录阻塞。

## 第 7 步：原库、回填、最终验证与合并

**规划：** 再次只读盘点，确定目标和服务占用；保留备份并实际恢复演练。使用显式 ID、当前任职属性和同库 hash 清单；公司归属已确认但缺失/冲突任职不推断。停写后最后备份，完整执行迁移图，逐项回填/约束和权限切换；记录前后 ID、外键、序列、登录身份和历史摘要。保留原库，不 drop/重建，不打印密钥。

**文件：** 现有 audit/apply_company_mapping、HR company_backfill、恢复演练脚本、新约束迁移、README/AGENTS/runbook、CI 和 owned-db 集成种子。

- [ ] 明确回填清单并核对冲突、实际权限转换；未解决项阻止对应发布。
- [ ] 后端完整单轮、前端全量和真实后端 E2E；外部环节分别标未完成，不用 mock 代替。
- [ ] 备份/恢复与停写窗口成功后原库升级、回填、约束及 ready/登录/既有项目闭环复测。
- [ ] 检查 main/远端变化并正常合并冲突；推送功能分支，验收满足后合 main，再推 main，不 force。
- [ ] 外部安全门槛未满足的能力保持关闭，结论只能是相应代码已交付，不能宣称七步全部真实完成。

## 执行记录

2026-10-12：确认最后工作日规则；真实对象与公网回调暂无，事件密钥变量未配置（仅检查存在性，不记录值）。主线对齐已解决三个文本冲突并新增迁移归并；后端首次被 Docker/数据库停止阻挡，启动既有 Docker 引擎后恢复连接，随后发现并修复迁移叶节点冲突。前端无参数导入调用已按新协议关闭，红灯已观察；对齐提交 a88ee0d，310 后端/93 前端专项通过。

第 1 步技术代码已实现：确认、逐项 Worker、成功项幂等、失败/部分失败、取消、有限队列/租约恢复和首次权威切换。TDD 红灯分别复现执行入口缺失、投递持事务、协议/权限/参数缺口及紧急关闭后不能取消；修复后扩大后端 348 项通过，收尾 28 项通过（37.70 秒），不是将两组相加。全量 Ruff（551 文件）、Django check/漂移、契约/生成客户端、typecheck/lint、旧同步页 7 项 Vitest 通过。第 1 步的原库发布及真实 Broker/Beat 未验收；步骤 2～7 尚未完成。

第 1 步提交 a0e6924。第 2 步技术代码已实现：结构化账号选择/预览、独立确认、IAM 单人命令、规范化回执关联和默认关闭开关。旧 broad-role/raw-records 方法在 GRANULAR 模式不能再写账号；既有负向授权校验仍保留，相关测试改为要求旧协议拒绝，新增真实正向账号命令与 HTTP 测试，不删失败测试。账号回归 394 项通过（81.41 秒），收尾 23 项通过（43.68 秒），两组重叠不累计。Ruff（559 文件）、Django check/漂移、契约/客户端生成、typecheck 通过；真实开通与原库迁移未执行，步骤 3～7 未完成。

第 3 步代码与本地 HTTP 闭环已完成：安全配置查询、结构化差异/映射/决策/确认/独立账号页面、精确导航权限。旧 JSON 编辑/无参数创建已替换；七条旧组件回归意图保留。新增回归复现并修复决策保存时确认入口未禁用，以及异步导入完成后配置/列表陈旧；映射编辑保留 user_id/union_id，不向页面暴露原始凭证。后端专项 315 项通过（80.01 秒），前端专项 34 项通过（12.54 秒）；lint、强制 tsc、build、Ruff（566 文件）、Django check/漂移和契约通过。生产 build 保留既有大块警告，不关闭阈值。浏览器 1 项通过（25.38 秒），随后新脚本入口再次执行通过；桌面/393px 截图已检查。测试只使用拥有的随机 PostgreSQL、随机 Vite 端口、合成 Session 和飞书 MockTransport；无原库/4175 改写，不能视为真实飞书/分布式 Worker 完成。
