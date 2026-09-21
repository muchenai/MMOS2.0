# Process Catalog

| 流程 | 触发条件 | 负责人 | 起点 | 终点 | 外部系统 | 状态 |
| --- | --- | --- | --- | --- | --- | --- |
| 飞书SSO登录 | 员工访问ERP | 待确认 | 飞书授权回调 | 建立ERP会话或拒绝 | 飞书 | scope-confirmed |
| 员工入职 | 入职资料确认 | 待确认 | 待入职员工 | 在职任职关系 | 飞书审批（待确认） | scope-confirmed |
| 员工转正/调岗/调部门/离职 | 人事异动发起 | 待确认 | 异动草稿 | 生效并保留历史 | 飞书审批（待确认） | scope-confirmed |
| 标注项目交付 | 项目建立 | PMO/项目角色待后续确认 | `WAITING_TRIAL` 待试标 | `CLOSED` 已结项，或 `VOIDED`/`CANCELLED` 终止 | 外部标注数据源待确认 | scope-confirmed |
| 产量工时质检与返工 | 批次分配 | 待确认 | 工作分配 | 产量和质量事实锁定 | 外部标注数据源待确认 | scope-confirmed |
| 薪资核算 | 核算周期开始 | 待确认 | 数据采集 | 复核并锁定 | 无银行/税务申报 | scope-confirmed |
