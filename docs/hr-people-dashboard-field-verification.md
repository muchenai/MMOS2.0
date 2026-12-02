# 人事看板字段来源核验

核验基线已更新至 main 提交 6ac13798（在初版基线 e5948953 后，提交 2896d74a 已接通正式入职建档写入 `Person.hire_date`，提交 f3f3fe00 已默认启用正式入职与新候选人库链路），需求依据为飞书文档《人事看板需求文档》修订版 6 及 MMOS 2.14.0 新人培训与候选人库交付约束。

## 已确认来源

| 统计字段 | 来源 | 可用范围 |
| --- | --- | --- |
| 人员唯一标识、员工编号、姓名 | hr.Person.person_id、employee_no、name | 展示和去重 |
| 当前人员状态 | hr.Person.employment_status | 待入职、在职、离职中、已离职 |
| 当前及历史部门、岗位 | hr.EmploymentAssignment 的生效区间和名称快照 | 结束日及事件日归属 |
| 入职日期 | hr.Person.hire_date（由正式入职建档写入，看板排除 `PENDING_ONBOARDING` 后计入） | 入职事件、在职天数、在职起始边界与全部期间起点 |
| 培训首日 | hr.ProjectTrainingEnrollment.started_on（旧培训流回退 `candidate.details.local_training.schedule.day_one`） | 正式入职建档写入 `Person.hire_date` 的已确认上游来源 |
| 最后工作日 | hr.Resignation.last_working_date，关联已应用、未撤销的离职审批 | 离职业务日和结束日在职边界 |
| 来源版本 | hr.PersonnelChange.result_version | 事件追溯和替代结果排除 |

现有离职生效策略使用最后工作日次日北京时间零点。该语义由 hr/lifecycle_policy.py 和离职审批应用流程共同实现。

正式入职链路建档时先以 `PENDING_ONBOARDING` 写入 `Person.hire_date`（看板跳过待入职），待合同真实签署生效转为 `EMPLOYED` 后进入当期入职与在职天数统计；早于 `hire_date` 的历史统计日不计为在职。存量老员工因历史人员补录尚未接通且通讯录同步不写 `hire_date`，缺失值继续通过 `hire_date_missing` 提示暴露，不编造历史入职事实。

## 仍待业务确认

| 字段 | 当前证据 | 处理方式 |
| --- | --- | --- |
| 员工类型 | 飞书 fldoawCl3d 有“兼职劳务、全职、职位未填写、在校实习生、往届实习生、实习-弃用”六个原值，但尚未完成逐值映射及历史生效区间 | 不改原始档案。看板按现有取值归类（如 FULL_TIME/全职合并；职位未填写归未填写），弃用及未知值保留待核实；两图和明细共用分组。展示归类不代表来源已核实，不用 person_type 替代 |

## 代码证据

- apps/erp-server/src/modules/hr/use_cases/people_dashboard.py 集中定义来源契约和核验状态。
- apps/erp-server/src/modules/hr/use_cases/formal_onboarding_registration.py 与 personnel_summary.py 在正式入职建档时将已确认培训首日写入 `Person.hire_date`。
- apps/erp-server/src/modules/hr/use_cases/training_checkouts.py 在签退匹配时锁定 `ProjectTrainingEnrollment.started_on`。
- apps/erp-server/src/modules/hr/use_cases/formal_onboarding_signing.py 在合同真实签署生效后将人员状态由 `PENDING_ONBOARDING` 转为 `EMPLOYED`。
- apps/erp-server/src/modules/hr/models/people.py 定义人员和任职区间。
- apps/erp-server/src/modules/hr/models/lifecycle.py 定义人事变动和离职事实。
- apps/erp-server/src/modules/hr/use_cases/approval_changes.py 将有效离职审批写入 Resignation.last_working_date。
- apps/erp-server/src/modules/hr/use_cases/historical_person.py 当前仍阻断未核实历史来源补录。

飞书文档第 4.1 节要求核对员工类型和培训首日含义。当前新入职链路已通过签退锁定与正式入职建档形成可核实的 `Person.hire_date`，因此看板放开 `hire_date` 与 `training_day_one` 统计；存量缺失和员工类型历史来源继续通过待核实提示显式暴露，不会用临时到岗日期、同步时间、培训状态或当前 on_duty_days 补齐历史事实。
