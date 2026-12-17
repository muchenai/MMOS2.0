# 2.17 人员保障办理与恢复

本台账不向政务网厅、保险公司提交申报，不建理赔／审批流，不改 HR 主库或一期五险表。工作人员在外部办妥后上传具体任务的回执。未完成真实联调时，不得把合成账单或演练回执用于生产。

## 独立授权与数据来源

- `/payroll/coverage` 可分别授权公积金和责任险。`payroll.view_housing_fund`、`payroll.view_intern_liability` 都要求独立全量范围；普通人事、PM、PA、PMO 或 `self` 范围不能替代。各险种 `manage_*` 才可办理；责任险月账最终确认另需 `payroll.confirm_liability_bills`；导出另外要求 `payroll.export_sensitive_payroll`，文件只使用已核准的字段。人员详情的「薪资与保障 → 公积金」也独立鉴权、按人员统一 ID 查询。
- 主库取当前生效的主任职、岗位、工作地点、用工/在职状态、雇主责任险字段；不读取飞书打卡地点、排班项目或调休池判定退保。已签主合同只按人员 ID 匹配；见习、兼职协议往届实习、线上、非实习不进入责任险名单。字段缺失或冲突待人事核实，不能把缺失填成线下。离职使用已经生效的最后工作日，不拿申请日期猜测。
- 没有生效覆盖的正式主体、月账费用口径、模板、波动阈值或通知参数时，只阻断相应功能；页面仍可读已经落盘的历史事实。

## 配置发布：无生产默认值

`PAYROLL_BENEFIT_COVERAGE_CONFIG` 是按月、按险种发布的 JSON 对象。下段只说明结构：所有主体、人员 ID、费用、截止日、模板列名均为**合成示例**，不是运营口径。每次发布携带 `version` 与可追溯的 `source_ref`；变更后未确认的月账须重新预检。`company:<id>` 指 HR 实际公司，`payroll:<id>` 指个人薪资档案的发薪主体，值是经核准的缴存／投保主体 ID。两种来源同时存在但指向不同主体时不猜测。

```json
{"months":{"2027-01":{
  "FUND":{"version":"example-v1","source_ref":"synthetic-fund-release","source_entities":{"payroll:111":222},"opt_in_person_ids":[],"variance_amount":"10.00","change_columns":{"employee_no":"工号","action":"办理类别","event_on":"生效事实日期"},"notifications":{"recipient_ids":[333],"max_attempts":3,"retry_seconds":300}},
  "LIABILITY":{"version":"example-v1","source_ref":"synthetic-insurance-release","source_entities":{"company:444":555},"billing_mode":"FIXED","monthly_premium":"17.50","refund_mode":"SAME_MONTH_ACTUAL","cutoff_day":19,"warn_before_days":2,"bill_columns":{"employee_no":"工号","premium":"缴费","refund":"退费"},"change_columns":{"employee_no":"工号","name":"姓名","action":"增减类别","location":"工作地点"},"notifications":{"recipient_ids":[333],"max_attempts":3,"retry_seconds":300}}
}}}
```

责任险 `billing_mode`：`FIXED` 逐人核验月单价；`ITEMIZED_ACTUAL` 按经办人提供的逐人实际明细，不按月总额均摊。`refund_mode`：`SAME_MONTH_ACTUAL` 只接受有当月退保回执的实退；`NEXT_MONTH_CREDIT` 只接受有上月退保回执的抵扣；`CALENDAR_PRORATA` 只配合 `FIXED`，还须明确 `refund_starts` 为 `STOP_DAY` 或 `DAY_AFTER_STOP`（按自然日和月末剩余天数，按分四舍五入）。多段退保不能按单段公式登记。实际样板、主体、费用与截止日由经办人确认后才发布。

## 从入职到实缴

1. 点击「预检今日生效事实」核对人员 ID、主体、业务类别、事实日期和轮次。公积金 15 日及之前归当月 15–20 日轮；15 日后归次月月初轮。生成待办不改变真实状态。责任险入职／转线下产生增员；已生效离职、转全职、转线上产生减员；调休、换项、项目支援不产生退保。主动停保须写人工依据。
2. 公积金档案核实账号、城市、基数及个人／单位比例。账号与代缴说明加密保存。实际提交后登记「已提交」，上传本次提交对应的可读 PDF、PNG 或 JPEG 回执（≤2 MiB），等待私有归档 `READY`。按回执登记成功或失败、实际生效日及费款月。退保／封存、暂缓、补缴、重入都留任务与回执流水；失败只标失败，可重新提交，不用原失败回执冒充新成功。换主体须先有原主体封存回执才能在新主体增员。
3. 财务从现有薪税导入页上传已封板重庆 `.xls` 或成都 `.xlsx`。财务版本 `PAYROLL_STATUTORY_IMPORT_CONFIG.periods` 确认工资月、费款月、主体、来源 SHA-256，并用 `fund_types` 将**每份文件指纹**映射为 `NORMAL` 或 `BACKPAY`。不根据文件名、表头额外列或金额猜测是补缴。旧的显式 `person_ids` 发布名单在没有任何回执来源混用时仍兼容正常缴存；重复／矛盾的主体或名单源须清理后重预检。用真实回执建名单时，不再把同一人重复列在显式名单里。
4. `NORMAL` 匹配当期在缴依据，已封存只允许核验封存行（个人／单位均不扣）；`BACKPAY` 必须有人、主体、费款月完全相符的独立补缴成功回执。两种文件可同批原子确认或分批确认；同人同项再传，或换金额试图再占同一类型，均阻断，不能手工解除。保护旧正常 Posting、不改旧数据；新明细固定原始行、证件查重摘要、分类、回执、主体、费款月与两侧金额。只有确认成功才进入个人 `AZ` / 单位成本。出现漏缴、多缴、姓名不符、证件异常/重复或月度个人/单位异常波动时，请沿预警的批次或来源行回查。
5. 责任险按「投保主体＋月＋人员」手录，或导入 UTF-8 CSV／单 Sheet `.xlsx`。列名用该月 `bill_columns` 原样发布，工号为**完整文本**。核对缴费、退费声明合计与逐人金额，重复、漏人或没有成功回执的错主体人员不能通过。经办完成后由独立授权人确认，后续预算只读取确认行的单位实缴减退费；无确认记录是缺失，不是零，不进入员工代扣。

## Celery 与失败恢复

- Worker imports：`modules.payroll.coverage_tasks`；Beat：北京时间每日调用 `payroll.coverage.daily`。任务先读主库、生成待办，再产生「应保未保」「应退未退」「临近截止未确认」事件；公积金还产生月初／15 日轮次提醒和月对账异常。
- 外部副作用在事务提交后投递。`payroll.coverage.archive(evidence_id)` 将加密暂存转入私有 Django `default_storage`，自动有限重试；未归档不能登记成功。Storage／Broker 恢复后可再次上传**同一任务同一版本**回执续办；请勿操作存储路径或使用公开 URL。
- `payroll.coverage.notify(notice_id)` 逐接收人重新确认当前权限，以稳定消息键去重，不向飞书发送个人金额、姓名或证件。一日/一类/一接收人一条。`FAILED` 核实身份映射或 Broker；`UNKNOWN`（以及工作进程异常中断后的 `SENDING`）须先在外部核实未送达，再按原事件补发。自动和人工均受发布次数上限约束；达到上限后不得换键绕过。发送失败不回滚 ERP 事实。
- `services.coverage.confirmed_employer_fund_for_people(工资月, person_ids)` 汇总已确认正常＋补缴单位金额。`services.coverage.confirmed_employer_liability_amounts(归属月, entity_ids)` 返回月账净单位费用，未确认主体不返回键。
- CLI 前缀 `payroll.coverage.*`；读 `payroll:coverage:read`、写/上传 `payroll:coverage:manage`、确认 `payroll:coverage:confirm`、导出 `payroll:coverage:export`。所有写入需稳定幂等键；回执确认、月账确认、导出、通知补发还需 session 确认。回放重新校验业务权限。

## 定向验证

仅用隔离测试账号、临时私有 Storage 和合成证件/文件，通知发送器用测试替身。运行 `test_benefit_coverage.py`、`test_coverage_controls.py`、`test_fund_supplement.py`、`test_statutory_batches.py`、`test_statutory_import.py`；前端运行 `PayrollCoveragePage.test.tsx` 和 `StatutoryBatches.test.tsx`。不得对业务库运行本流程，不需要拿真实银行／证件资料或飞书收件人做测试。自动化测试不是实网联调或浏览器验收。
