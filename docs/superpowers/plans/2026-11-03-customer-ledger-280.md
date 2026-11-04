# MMOS 2.8.0 客户台账调整实施计划

来源：飞书 `VfPYdcJjPogQG7xwzUwcz09EnEe`，修订24；已确认开始开发。
用户确认：现有客户主库作为已签客户人工维护范围；保留是否需要签单配置。
工作分支：codex/customer-ledger-280，基线 d9c80b1。既有 main 试标页面改动不带入。

## 规则

- 共享 Customer；新客户联系人仅客户和姓名，客户内去首尾空白判重，跨客户不合并。
- 财务/增长部维护客户；仅持有增长部相应权限者维护联系人和访问拜访（含最近拜访日期）。
- 项目 PM 详情只看本人当前项目实际关联联系人；候选名单在有权编辑的申请/项目上下文按客户查询，不扩大详情权限。
- 三个角色 customer_poc/customer_pm/resource_bp 均支持任意多选、同人跨角色、清空。同角色去重。
- customer_type 使用 DIRECT/RESELL/null，项目级保存，不继承主项目。不改变既有签单配置。
- 申请生效时冻结名单/姓名；项目当前姓名随联系人更名；项目变更历史冻结前后名单/姓名。
- 联系人存在申请、项目当前/历史或拜访引用时禁止换客户；本期无联系人/拜访删除、停用或批量导入。
- 拜访实际日期及内容必填，DDL/问题/备注为可空自由文本。最近日期以 Max(visit_date) 查询，不手工写入。
- 客户停用仅限制新开票；保留历史需求/立项引用保护，增加新关联保护。正常API/UI停用后无重新启用入口。
- 旧对接人/客户经理不再正常读写，数据库历史原值保留；不自动转换新角色。
- 同步允许部分成功，持久化待处理记录并幂等重试；已开票快照不覆盖，已回款账期不重算。

## 任务及文件边界

1. 联系人与项目客户信息后端：新 models/customer_contacts.py、customer_contacts_schemas.py、customer_contacts_api.py、use_cases/customer_contacts*.py、权限目录及后端测试。
2. 财务兼容：catalog.py、客户DTO、customer_finance_sync.py 模型/用例、同步任务和测试。保留requires_quotation_signing，取消contact_name正常读写，限制重新启用和幂等命令。
3. 立项与项目集成（主代理）：applications.py、subproject_applications/reviews/fields、creation/project_basics等入口，项目/申请DTO与查询投影；新字段所有入口一致，历史与当前分离。
4. 前端：共享联系人多选、客户详情/联系人/拜访、申请字段、项目客户信息面板、项目列表；Ant Design组件优先，按capabilities显示入口。前端用生成client。
5. 主代理统一注册新model/service/router/task，生成新Migration、OpenAPI及客户端。无实际业务库迁移、无发布授权推断。
6. 隔离PostgreSQL+Redis验证权限矩阵、空值/多人、历史、幂等、并发、停用、财务同步；ESLint/TS/Vitest/Playwright，Ruff/Django/check/drift。审查后交付。

## 协作API约定

新路由均在 /api/v1/annotation-projects 下：

- GET customer-contacts/capabilities → {can_view_all,can_manage,can_view_visits,can_manage_visits,can_manage_project_customers_all}
- GET customer-contacts?customer_id&search&offset&limit → {count,items:[{id,customer_id,customer_name,name,version,can_edit,can_view_visits}]}
- POST customer-contacts → {customer_id,name,idempotency_key}
- GET/PATCH customer-contacts/{id}（更新version/customer_id/name）
- GET customer-contacts/{id}/projects → {count,items:[{project_id,project_code,project_name,roles}]}
- GET/POST customer-contacts/{id}/visits → VisitPage/VisitOut；POST有idempotency_key
- PATCH customer-visits/{id} → version/visit_date/content/next_visit_ddl/open_issues/remarks
- GET customer-contacts/{id}/visit-summary → {last_visit_date}；仅拜访授权
- GET customer-visits/{id}/history → {items:[变更前后内容、时间、操作人姓名]}
- GET customer-contact-options?customer_id&application_id?&project_id?&search&offset&limit → {count,items:[{id,name}]}
  新申请无ID时按既有创建资格校验；已有上下文需校验可编辑权限和客户归属，不允许凭任意customer_id越权列表。
- GET/PATCH projects/{project_id}/customer-information → {project_id,version,customer_type,customer_poc_ids,customer_pm_ids,resource_bp_ids,customer_poc:[{id,name}],customer_pm:[],resource_bp:[],can_edit}
- GET projects/{project_id}/customer-information/history → {count,items:[{id,before,after,actor_name,created_at}]}

申请输入在原字段层加入 customer_type/customer_poc_ids/customer_pm_ids/resource_bp_ids；原申请输出 snapshot 保留值。
项目列表/详情公开上述 current 简要字段，不附拜访信息。
详细 DTO 以实现和生成契约为准；不创建外部客户登录账号。

## 进度

- [x] 联系人/拜访/项目客户信息领域与权限
- [x] 财务客户兼容及同步
- [x] 立项生命周期集成
- [x] 前端闭环
- [x] 迁移、契约、隔离测试与最终审查

## 实现与使用说明

- 当前工作区分支 `codex/customer-ledger-280`。新增迁移 `annotation.0100_customer_ledger_contacts`，OpenAPI及TypeScript客户端已更新。
- 客户台账详情增加客户联系人和关联项目页签；联系人详情按授权显示拜访记录，支持新增、修改、历史和最近拜访日期。
- 立项申请增加客户类型、客户POC、客户PM、资源BP；项目详情“客户标识与签单”可维护项目客户信息和查询历史。项目列表的列配置提供对应四列。
- 客户停用只限制新的开票业务，正常需求、立项和客户联系人仍可使用。客户编号保持系统生成，现有是否需要签单配置保留。
- 新权限使用现有权限管理显式授权。客户主库维护继续使用 `annotation.manage_customers`。客户增长角色按需授予 `view_customer_contacts`、`manage_customer_contacts`、`view_customer_visits`、`manage_customer_visits`、`manage_project_customers`；财务、PMO只需联系人全量查看授权，拜访权限独立。项目PM按现有本人项目维护权限编辑四项客户信息。
- 持任意客户域权限可读客户基础目录，目录仅返回ID、编号、名称和全称；不能据此读取财务详情、全部项目详情或拜访正文。联系人管理及拜访管理同时要求对应查看权限。
- 当前前端创建客户始终携带幂等键；创建接口仍兼容旧调用方省略幂等键。相同内容更新不增加版本或重复投递同步。
- 财务同步仅更新待处理开票资料及未全额回款应收账期，失败按对象记录并支持重试；已确认开票快照和已结清应收日期保留。
- 旧子项目继承令牌继续使用原哈希输入，旧字段只在存储和兼容校验中保留，正常响应不返回该字段。

## 本地验证记录（2026-11-03）

- 隔离PostgreSQL 18及Redis完成联合后端回归，340项通过。另有客户域独立40项、项目V1 45项回归通过，存在与联合回归重复的用例，不相加计数。
- 相关8个前端测试文件102项通过；创建时间展示另跑客户详情8项通过。
- Playwright模拟API验证1440px与390px两种布局，联系人创建、拜访保存及项目多人选择共2项通过。此项为浏览器模拟接口测试。
- Ruff、ESLint、TypeScript、Django check、迁移漂移检查、契约一致性、diff检查通过；检查工具51项通过。
- 扩展性能测试中，项目列表及详情用例通过；`test_project_fixed_read_performance.py`有13个设置错误和2个失败。对未修改基线 `d9c80b1`抽取代码后复现三类原因，分别是缺失权限夹具、旧执行计划权限夹具和缺少scopes的授权测试替身。本次没有修改该历史测试文件，也不将其计入通过结果。
- 所有数据库验证使用临时隔离测试库，实际业务库迁移及运行服务更新仍为后续发布步骤。

### 最后复验与资源状态

- 项目列表/详情查询性能与旧子项目令牌兼容专项19项通过。
- 最终生产前端构建通过；Vite仍有现有大分块体积提示。
- 最终共享静态检查、生成契约一致性和diff检查通过。
- 测试容器 `mmos-customer-finance-280-test`、`mmos-customer-finance-280-redis` 已停止。删除临时资源命令被执行策略拦截，临时文件及停止的测试容器保留；浏览器测试自启4197服务已退出。
