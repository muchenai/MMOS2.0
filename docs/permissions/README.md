# Permissions

权限设计至少区分用户身份、组织范围、数据范围、操作权限和敏感字段可见性。飞书 OAuth 只解决身份认证，不自动等于 ERP 授权。

后续在此维护角色—能力矩阵与数据范围规则；未确认前默认拒绝写操作。

## PM / PMO 立项入口（2026-10-19）

| 入口 | 责任 PM | 生效方式 |
| --- | --- | --- |
| PM 承接需求、PM 子项目申请 | 固定为本人 | 提交给其他合格 PMO 审核 |
| PMO 发起普通项目、子项目 | 由发起人明确指定 | 确认后直接立项；子项目同时确认初始报价 |

PMO 新入口要求当前有效任职属于已配置的 PMO 部门，并且具有：

- `annotation.assign_application_pm`（全量）：新增“PMO发起立项并指定PM”。
- `annotation.direct_create_project`：既有直接立项权限。
- GRANULAR 模式：`annotation.view_application`、`annotation.edit_application` 均为全量；LEGACY 模式要求全量项目查看。
- 普通项目还需要可用需求或全量需求查看权限；子项目还需要 `annotation.create_subproject`，为其他 PM 发起时范围须覆盖他人（通常配置全量），不能仅有本人范围。撤回等操作仍需各自权限及数据范围。

新权限通过 annotation 0064、iam 0024 注册，不自动授给任何人员、部门或角色，不从旧大权限推导。转换覆盖版本更新为 `pmo-initiation-manual-grants.v9`，旧转换预览应重新生成。部署时执行完整 Migration 图后，再由管理员明确授权；开发验证不代表业务库已经升级或授权。

PM 候选只包含有效内部人员、有效且员工编号及允许租户匹配的账号，并要求可查看本人项目；离职中、已离职及集成账号不进入候选。指定 PM 不会自动赋予其其他业务权限。保存、确认时重新校验，避免列表加载后的撤权或人员变化绕过约束。

申请保留真实发起人和独立责任 PM。PMO 只能在自己的可编辑草稿中改 PM，已立项项目使用既有项目转派流程。直接立项记录 DIRECT 与操作日志，不生成虚假自审、审核待办或审核通过动作。新增 PM 入口始终走审核；无入口标记的历史普通申请保留原直接立项兼容行为。

PMO 普通入口：`/applications/pmo`、`/applications/pmo/requirements`、`/applications/pmo/pm-options`（均位于项目 API 前缀下）。子项目草稿显式传 `initiation_entry=PMO` 与 `pm_id`，确认调用 `subprojects/applications/{id}/direct-initiate`。两类入口不能通过修改请求参数互相转换。
