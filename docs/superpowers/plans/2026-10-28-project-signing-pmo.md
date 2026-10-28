# 项目签单独立维护 Implementation Plan

**Goal:** 客户配置改为是否需要签单，立项通过即可由 PMO 维护，签单可后补且不阻塞报价/启动。
**Architecture:** annotation 拥有项目签单事实、历史和待办；IAM 提供独立签单权限及项目范围；受控附件经 integration；现有报价历史保留。
**Baseline:** main abd5605；复用 project-flow-rev7 隔离工作区，新分支 codex/project-signing-pmo。保留 main 未提交看板改动。

## 已确认规则
- 客户字段文案是否需要签单。新项目立项时冻结要求，客户后改默认不影响存量项目。
- PMO 公共待办池：PMO资格+维护权限+项目数据范围；管理员可操作；PM只读自己可见项目。
- 独立项目记录在无报价时可创建/维护。确认时间、有效SIGNING附件必填；AIDP两项与备注选填；修改已确认资料必填原因。
- 未签单不阻塞报价提交、审核、免审、子项目初始报价和启动。其他前置条件不变。
- 项目详情客户标识与签单为统一填写/修改入口；旧报价接口不能绕过新权限。
- 活跃项目缺签单生成唯一待办；完成关闭；结束/取消保留记录但不催办，允许PMO补录。旧报价只读历史保持。
- 历史资料迁移保留来源；无效/缺失凭证不认定完成；待启动项目仅在既有报价与双表齐全时通过现有服务重判，不复活结束项目。

## 任务
- [x] T1 后端项目记录、历史、迁移、权限、独立签单API、文件权限、PMO待办与测试。
- [x] T2 解除报价/启动/子项目签单前置，挂接立项初始化和旧接口兼容，迁移预览及重判工具。
- [x] T3 客户文案、项目详情表单/历史、PMO待办分类、报价表单去前置和前端测试。
- [x] T4 OpenAPI生成、集成回归、Playwright、Ruff/ESLint/TS/迁移检查、独立审查与运行说明。

## 契约
GET/PUT /api/v1/annotation-projects/projects/{project_id}/signing；GET /api/v1/annotation-projects/project-signing-todos。
签单读取返回 project_id, required, state, version, aidp_project_id, aidp_subproject_id, signing_confirmed_at, signing_file_id/name/content_type, remarks, updated_by_name, updated_at, can_manage, history。
PUT payload：version,idempotency_key,aidp_project_id,aidp_subproject_id,signing_confirmed_at,signing_file_id,remarks,reason。保存完整资料即确认，不增审批。
签单状态沿用CONFIRMED/PENDING/NOT_REQUIRED/HISTORICAL投影兼容，页面显示已签单/待签单/无需签单/历史待核对。
待办分页items/count，每项id,project_id,project_code,project_name,customer_name,pm_name,created_at,status,target_url。状态OPEN/DONE/CANCELLED；按权限过滤，签单头部计数包含OPEN。
独立权限 annotation.view_project_signing / annotation.manage_project_signing；保持合法PM可见项目内只读兼容，不能借报价写权限提交签单。

## 验证边界
只开发与隔离测试，不迁移实际业务库、不发布服务、不更改真实用户授权；部署前提供迁移预览和运行说明。

结果与升级步骤见 [项目签单运行手册](../../runbooks/project-signing-pmo.md)。分支 `codex/project-signing-pmo`，本任务未执行提交、推送或部署。
