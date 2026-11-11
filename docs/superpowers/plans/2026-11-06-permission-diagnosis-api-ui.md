# 批次 3：只读诊断 API 与操作诊断页面

> **For agentic workers:** Use subagent-driven-development, test first, independent review and isolated verification. User explicitly requested completing API and UI without further stopping. No feature commit/deployment.

**Goal:** 完成立项通过/退回、报价提交、项目成本查看的对象级诊断，从权限管理可实际查询。
**Architecture:** IAM 拥有独立诊断授权、身份/授权来源、路由 DTO 与审计编排；annotation 经 services.py 提供对象候选及领域只读事实，复用已抽取决策；审批信息仅经 approval.services 查询。前端使用生成 Client。
**Tech Stack:** 既有 Django5.2/Python3.13/PG18、React19/TS/AntDesign。
**Spec:** docs/superpowers/specs/2026-11-06-admin-high-priority-design.md §8；object-permission-diagnosis-audit、object-permission-decisions 报告。

## Global Constraints

- 保留现有全部未提交改动，特别是 shared decisions 与前一轮 HR/验收推广；不改审批策略/允许集合/签单独立规则/成本明细门槛。
- 首批仅有效非集成超级管理员；独立权限标识 `iam.diagnose_object_permissions`，注册但不向普通角色默认授予。普通用户即使手工持有该 permission 也不开放首批入口。
- 诊断人、被诊断人员及其真实 User 分开；不创建 Session、不冒充登录、不暂时增权。
- 诊断人不可见/不存在对象统一404。被诊断人无权限时是诊断的 blocked 结果，不与诊断人的入口拒绝混淆。无用户关联、停用、访问终止也能得到安全的阻断说明。
- 只读业务：不修改业务/权限、不触发任务/外部调用；仅追加必要的脱敏诊断审计。不得执行真实提交再回滚；不得通过成本计算探权限。
- 响应不能含金额、薪资、附件正文、表单快照、内部异常或凭据；仅必要标识、版本、状态与稳定码/短中文说明。
- 不新建规则引擎；无法从已有决策分辨的原因用诚实的组合说明，不能猜测过期/候选原因。未知操作422，不套用粗权限。
- API仅显式点击执行，无自动每行诊断或轮询；前端参数变化清空旧结果，取消/迟到请求不能覆盖当前参数，401/403清理并停止自动重试。
- HTTP契约需 pnpm api-client:generate 与 contracts:check；后端测试仅既有独立PG18/Redis gate，干净快照和字节hash；前端 Vitest/ESLint/TS/Playwright。
- 原3项旧回归失败已有a112干净基线证据，单列记录，不修改原断言或业务策略掩盖。

## Fixed contract

POST `/api/v1/iam/authorization/diagnosis`, input `PermissionDiagnosisInput`:
`person_id:int>0, object_type:'application'|'project', object_id:int>0, operation:'application.approve'|'application.return'|'quotation.submit'|'project_cost.view'`。
类型/操作不匹配422。报价自动识别现有草稿提交/无记录新建/退回重报，结果显示entry；未提供未来输入时必须conditional。

GET `/api/v1/iam/authorization/diagnosis/options`, query `object_type,search='',offset=0,limit=20(max50)`；response `PermissionDiagnosisOptions {count,items:[{id,label}]}`。有界分页、脱敏标签，空结果不伪造候选。人员使用既有PersonSelect/people-options。

`PermissionDiagnosisOut`:

- `evaluated_at:datetime, evaluator_id:int, person_id:int, person_name:str, subject_user_id:int|null`
- `permissions_mode:'LEGACY'|'GRANULAR', authorization_revision:int|null`
- `object_type, object_id, object_label:str, object_version:int|null, operation`
- `outcome:'allowed'|'blocked'|'conditional'`, `entry:str|null`, `submission_mode:'direct'|'review'|null`
- `checks: list[DiagnosisCheck]`: `key,layer('identity'|'permission'|'scope'|'business'|'input'),state('pass'|'fail'|'pending'),reason_code,label,detail(default''),blocking:bool(defaulttrue)`。
- `permissions: list[DiagnosisPermission]`: `code,label,effective_scope,allowed:bool,sources:list[DiagnosisSource]`。
- `DiagnosisSource`: `reference:str,kind:str,label:str,effect:'allow'|'deny',scope:str,state:'effective'|'expired'|'not_started'|'inactive'|'not_applicable'|'legacy_ignored'|'unavailable',matches_object:bool|null,valid_from:datetime|null,valid_until:datetime|null`。失效来源只用于解释，不参与有效判断。
- `versions: list[DiagnosisVersion {kind:str,id:int,version:int|null}]`
- `field_access:list[DiagnosisField {key,label,allowed:bool,reason_codes:list[str]}]`, `pending_checks:list[str]`, `suggestions:list[str]`（固定建议码，前端使用本地受控链接映射）。

上述字段必须显式schema/生成；不返回任意业务dict。`allowed`只是评估时点可见性/资格；提交操作只要还有未检验条件即conditional，不能宣称必定执行成功。

## Domain interface (Task2 produces, Task1 consumes)

`annotation.services.permission_diagnosis_options(evaluator, *, object_type, search='', offset=0, limit=20)` 返回上面候选dict。

`annotation.services.permission_diagnosis_facts(evaluator, subject, *, object_type, object_id, operation)` 返回dict：
`object_label,object_version,owner_person_id:int|null,assigned:bool,permission_codes:list[str],checks,field_access,pending_checks,versions,qualified:bool,entry,submission_mode`。
这里 checks/field_access/versions shape 与以上DTO一致；subject是实际User或None。不带Model对象、金额或正文。对象由evaluator真实可见集合读取；subject无权时blockedfacts。两服务内部也调用IAM公开诊断guard。调用时使用关键字，避免跨任务签名漂移。

`iam.services.require_permission_diagnosis(evaluator)` 返回数据库重新读取的有效超管，否则PermissionDenied；`can_diagnose_object_permissions`同规则布尔。Task1提供给Task2/能力投影。

## Task 1: IAM独立授权、来源说明与API

Files: iam/models/authorization.py、新增0032 migration、diagnosis_schemas.py、use_cases/permission_diagnosis.py/必要来源辅助、api.py/services.py；audit/services.py白名单；annotation/use_cases/access.py仅operations能力注入。

- [x] RED：普通授权也不得诊断、失活/集成/访问终止超管拒绝、主体缺关联/过期/明确禁止、请求schema、目标不存在/不可见统一、安全审计与无业务写入。
- [x] 先实现契约schemas和fresh guard并通知Task2；注册独立标识但不自动授权。能力 `operations['iam.diagnose_object_permissions']` 必须来自guard，不直接信任一般权限目录的all。
- [x] 身份状态单独解释：login_ready与任职不是全操作统一总开关，超管按现有特殊语义；普通主体最终决策由领域与IAM现有服务计算。
- [x] 对相关permission来源，复用IAM上下文/active/matches；有效、到期、未生效、停用、旧迁移来源明确区分，匹配对象self/assigned需使用领域owner/assigned。LEGACY实时Django来源与GRANULAR分开，不让忽略来源参与判断。不要调用revision()get_or_create或整库fingerprint。
- [x] 调领域公开服务编排结果，取实际AuthorizationRevision只读版本，追加脱敏审计（evaluator/object/person/operation/outcome/reason codes）。输出前重新校验诊断人，避免处理中撤权泄露。
- [x] 契约/API测试、既有权限回归与独立审查；不运行创建/审批/报价写函数模拟。

## Task 2: annotation领域事实查询

Files: 新use_cases/permission_diagnosis.py（可按领域拆分）、annotation/services.py仅追加公开wrapper；必要approval.services只读查询（禁止跨模块内部导入）。

- [x] RED：当前真实决策与诊断方向一致、立项自审/候选/assigned/状态轮次/普通子项目、报价新旧职责/范围/草稿来源、成本字段及人员明细独立；无权限或无关联主体不抛不安全内部错误。
- [x] 两个公开接口遵循固定contract；evaluator先验证权限及对象可见性；options不返回主体无权限制，因为筛查主体无权正是诊断目的。
- [x] 立项复用application_review_decision，额外只读检查SUBMITTED/未建项/当前任务及快照；通过的建项前完整验证若未提取必须pending，退回不能要求建项成功。
- [x] 候选与权限分开显示；冻结名单/当前来源资格经approval公开函数，不能从显示标签猜测。返回任务/assignment/策略版本。
- [x] 报价复用quotation_operation_decision/direct/eligibility，source facts只读。entry自动create/submit/requote，已成功不能当成提交允许；真正载荷价格材料、版本幂等留pending。签单不新增阻断。
- [x] 成本先核对主体项目与经营读范围，复用cost_visibility_decision，仅返回布尔/码；不调用project_cost_profit或报告计算。成本汇总可见而明细不可见不把整体误判为全部不可看。
- [x] 新测试与相关既有回归；保留能力/写入口继续复用原共享规则。

## Task 3: 权限管理操作诊断界面

Files: features/permissions 新OperationDiagnosis.tsx/API方法/局部样式测试，PermissionManagementPage.tsx 与app/AppRoutes.tsx仅capability传递。

- [x] 新tab“操作诊断”仅在canDiagnose=true显示，默认false；选人员→三方向操作（立项可选通过/退回）→远程搜索单据。已支持操作固定枚举，不推断其他操作。
- [x] 通过生成API Client加载有界候选并手动诊断，按钮防重复；参数改变/账户切换/权限撤销清空结果并废弃旧请求。不能缓存他人诊断结果到浏览器storage。
- [x] 展示评估时间/版本、被诊断人、对象、结果，五层检查、授权来源有效期和明确禁止、成本各字段、待校验项、可控配置建议。普通登录失效/403/404/空候选/网络失败状态清晰，错误不显示原对象残留。
- [x] 文案说明仅解释不授权，conditional不是必定成功。桌面/窄屏表格内部滚动，长名称可读，键盘标签齐全。复用既有UI样式不整体重做权限页。
- [x] Vitest覆盖迟到响应、字段改变、双击、撤权/403、source状态、无金额；Playwright合成API验证desktop/narrow完整路径及拒绝。

## Task 4: 集成契约、验证与交付

- [x] 依照backend实际schemas执行pnpm api-client:generate及contracts:check，前端只用生成Client。
- [x] 冻结source到干净临时验证副本，既有隔离PG18/Redis门禁执行新增/相关权限决策/API回归，Ruff/check/migrationdrift；不使用业务DB。
- [x] ESLint、TypeScript、Vitest、Vitebuild与Playwright；独立每任务及整体审查，修复发现的问题。
- [x] 交付API和页面都完成；如实记录历史基线失败、未部署/迁移状态、未提交状态。此前main及本地监听进程保持不变。

## Completion evidence

Completed 2026-11-06. Final implementation and verification report: `docs/superpowers/reports/2026-11-06-permission-diagnosis-api-ui.md`. Local targeted backend59/frontend43/browser3 passed; static/types/build/contracts passed. One existing capabilities query-budget failure independently reproduced on clean a112 (85 vs threshold35; current86). This is not a full-suite or remote-CI green claim. Working branch remains uncommitted; no migration/service deployment.
