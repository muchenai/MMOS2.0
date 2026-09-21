# Entity Dictionary

| 实体 | 定义 | 归属模块 | 唯一标识 | 生命周期 | 状态 |
| --- | --- | --- | --- | --- | --- |
| 员工 | 企业人员主档，不等于ERP登录账号 | hr | 待确认 | 建档至离职后归档 | scope-confirmed |
| 任职关系 | 员工在公司、部门和岗位上的有效任职 | hr | 员工编号规则待确认 | 入职至离职 | scope-confirmed |
| 标注项目 | 标注业务管理和交付的根对象 | annotation | 项目编号 | `WAITING_TRIAL` 建档至 `CLOSED`/`VOIDED`/`CANCELLED` 终态 | scope-confirmed |
| 项目成员 | 员工参与标注项目的职责关系 | annotation | 待确认 | 加入至退出 | scope-confirmed |
| 标注批次 | 项目内可分配、统计和验收的工作批次 | annotation | 批次编号规则待确认 | 创建至验收 | scope-confirmed |
| 工作分配 | 批次工作向员工或小组的分配 | annotation | 待确认 | 分配至完成/撤销 | scope-confirmed |
| 产量记录 | 已完成标注工作数量事实 | annotation | 来源幂等键待确认 | 产生后只追加修正 | scope-confirmed |
| 工时记录 | 员工在项目或批次上的工作时长事实 | annotation | 待确认 | 填报至锁定 | scope-confirmed |
| 质量检查 | 对产出进行抽检或全检的结果 | annotation | 待确认 | 检查至确认 | scope-confirmed |
| 返工记录 | 质量问题触发的返工及复检记录 | annotation | 待确认 | 发起至关闭 | scope-confirmed |
| 交付验收 | 批次或项目交付结果及确认历史 | annotation | 待确认 | 提交至通过/驳回 | scope-confirmed |
| 薪资批次 | 某核算周期的试算、复核和锁定容器 | payroll | 薪资月份+批次规则待确认 | 草稿至锁定 | scope-confirmed |
| 薪资明细 | 员工在薪资批次中的核算结果和历史版本 | payroll | 待确认 | 试算至锁定/修订 | scope-confirmed |
| 审批实例 | 固定流程的一次运行记录 | approval | 待确认 | 发起至通过/驳回/撤回 | scope-confirmed |
