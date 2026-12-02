# 人事看板字段来源核验

核验基线是 main 提交 e5948953，需求依据为飞书文档《人事看板需求文档》修订版 6。

## 已确认来源

| 统计字段 | 来源 | 可用范围 |
| --- | --- | --- |
| 人员唯一标识、员工编号、姓名 | hr.Person.person_id、employee_no、name | 展示和去重 |
| 当前人员状态 | hr.Person.employment_status | 待入职、在职、离职中、已离职 |
| 当前及历史部门、岗位 | hr.EmploymentAssignment 的生效区间和名称快照 | 结束日及事件日归属 |
| 最后工作日 | hr.Resignation.last_working_date，关联已应用、未撤销的离职审批 | 离职业务日和结束日在职边界 |
| 来源版本 | hr.PersonnelChange.result_version | 事件追溯和替代结果排除 |

现有离职生效策略使用最后工作日次日北京时间零点。该语义由 hr/lifecycle_policy.py 和离职审批应用流程共同实现。

## 仍待业务确认

| 字段 | 当前证据 | 处理方式 |
| --- | --- | --- |
| 入职日期 | Person.hire_date 当前库无可核实实值。正式入职来源和历史补录流程没有形成可用样本 | 看板标记 NEEDS_CONFIRMATION，不把 hire_date 计作有效入职事件 |
| 员工类型 | 飞书 fldoawCl3d 有“兼职劳务、全职、职位未填写、在校实习生、往届实习生、实习-弃用”六个原值，但尚未完成逐值映射及历史生效区间 | 不改原始档案。看板按现有取值归类（如 FULL_TIME/全职合并；职位未填写归未填写），弃用及未知值保留待核实；两图和明细共用分组。展示归类不代表来源已核实，不用 person_type 替代 |
| 培训首日 | candidate-samples/training 只有到岗日、培训状态和计划字段。到岗日仅用于当天入口，培训状态不能推导实际培训日期 | 只能作为佐证，不能生成入职或任职周期事实 |

## 代码证据

- apps/erp-server/src/modules/hr/use_cases/people_dashboard.py 集中定义来源契约和核验状态。
- apps/erp-server/src/modules/hr/models/people.py 定义人员和任职区间。
- apps/erp-server/src/modules/hr/models/lifecycle.py 定义人事变动和离职事实。
- apps/erp-server/src/modules/hr/use_cases/approval_changes.py 将有效离职审批写入 Resignation.last_working_date。
- apps/erp-server/src/modules/hr/use_cases/historical_person.py 当前明确阻断未核实历史来源补录。

飞书文档第 4.1 节要求核对员工类型和培训首日含义。第 4.2 节把培训首日列为佐证来源，第 4.4 节明确当前缺口是可追溯的有效入职事件、任职周期、最后工作日权威映射和员工类型历史来源。因此本实现不会用临时到岗日期、同步时间、培训状态或当前 on_duty_days 补齐历史事实。
