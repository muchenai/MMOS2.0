# Domain Modules

本目录记录模块职责、术语、状态、关键不变量和跨模块关系。当前范围已经收敛；项目生命周期的冻结状态集合和转移矩阵见 [项目生命周期与状态流转](project-lifecycle.md)。

| 模块 | 职责 | 明确不负责 |
| --- | --- | --- |
| `iam` | Django Session、飞书身份绑定、角色、权限和数据范围 | 员工业务档案和领域审批 |
| `organization` | 公司、部门、岗位和组织层级 | 员工生命周期 |
| `hr` | 员工档案、入职、转正、调岗、调部门、离职和历史 | 招聘和薪资计算 |
| `annotation` | 项目、成员、批次、分配、产量、工时、质检、返工和交付验收 | 员工主档和工资核算 |
| `payroll` | 薪资采集、试算、核算、复核、锁定和历史 | 银行代发、税务社保申报和财务凭证 |
| `approval` | 固定流程的审批实例、任务、动作和流转 | 领域对象最终状态和通用BPM能力 |
| `integration` | 飞书、TOS和其他外部系统适配 | 领域规则 |
| `audit` | 操作、登录、敏感数据访问和导出留痕 | 替代业务历史表 |
| `assistant` | 基于当前操作者权限编排查询和受控操作 | 成为业务权威源或直接修改其他模块Model |

## 模块调用规则

- API 层只做协议解析、Schema校验和调用服务。
- 事务、权限、数据范围和状态变更放在目标模块 `services.py`。
- 跨模块写入只能调用目标模块公开服务。
- 外部副作用在事务提交后投递 Celery，并包含幂等键和有限重试。
- `approval` 完成后调用领域服务，由领域服务判断是否允许变更状态。
- `assistant` 每次操作都携带真实用户上下文，复用正常业务权限和审计链路。

组织管理的当前实现以 `organization.Organization` 维护公司/部门层级，以
`organization.Position` 维护公司级职位目录；`hr.Person` 与
`hr.EmploymentAssignment` 承载当前主任职和历史。飞书外部 ID、首次快照、
ERP 回写批次及对账由 `integration` 拥有，不把飞书租户等同于 ERP 公司。
上线切换流程见[操作手册](../runbooks/organization-feishu-sync.md)。

## 待确认材料

- `process-catalog.md`：流程负责人、入口、结束条件和异常分支。
- `entity-dictionary.md`：实体、唯一标识和归属模块。
- `field-dictionary.md`：字段口径、来源、敏感等级和校验规则。
- `open-questions.md`：会影响模型或实现的未决问题。
