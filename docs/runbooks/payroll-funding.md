# 备资预估与飞书审批核对（2.17 §5.1–5.2、§11）

备资页 `/payroll/funding` 使用**工资归属月**（例如 1 月 8 日备资选上年 12 月），不是发薪月。手动生成允许补做和重算，不以当天必须为 8、9 日作为门禁。它不会创建考勤周期、推进工资状态、占用培训款、生成工资条或成本分摊。

## 来源、口径与对账

- 同月按人取封口融合行；无封口时只读本期项目有效提交、职能补导、飞书成功读取快照或未封口融合行，不读草稿。职能人员不把项目天数再加一次。没有出勤时用有效薪资档案及企业工作日历估满勤，月中新入职从入职日算起；整月、单一月薪标准可辨认而无日历时，可给出带标记的档案月标准估算。不能可靠算日薪、分段或归属时标待补。
- 按档案逐段计算底薪和补贴。已发布的补贴、提成、培训应发等逐列覆盖同义参考来源；未发布的提成可先列档案 Offer 保底，内推及专项奖励可取已就绪一期台账，周期性专项补贴缺月度确认须待补。不能从培训记录更新时间猜工资归属月。浮动收入未齐时仍展示**已知构成**，不以此宣称整月收入已齐。
- 现金应发不含 `AS 补发应报税`。`AV/AW/AX/AY/AZ` 各自优先取当期确认，缺项才取上月**相同人员 ID 且相符员工号**的当前锁账版本；允许明确的零和个税退税。不能用姓名兜底或用已反锁历史版填数。新员工无基线标待补。
- 基础工资读取归属月主任职和当期各段的日、月薪标准。上月离职空行不产生法定日工资。新入职、月中转全职或离职按实际在职区间估算，主任职不全时标待核。已封口且有逐段计薪核准件时，备资沿用试算认可的分段。历史见习、通勤及稳岗分别按当月快照、任职期限、资格生效及取消月份复核。
- 职能补导有明确年假天数时，年假工资计入备资。例：月标准 6,300 元、应勤 21 天、出勤 20 天、核实年假 1 天时，基础工资 6,000 元和年假工资 300 元同时列入已知小计。未观察到年假时保留已知基础工资，并标记“带薪年假天数待补”；已核的零可正常参与完整收入计算。飞书请假核验格式见 [月薪分段与来源依据](payroll-rate-evidence.md)。
- 行、公司和主体分别留存完整预估与已知小计。部分代扣已知可以列代扣小计，但该人的代扣未齐时不计入“可估行实发小计”。没有完整可比金额时不算差额，基数为零时不算环比率。仍未归属主体的人员单列，主体金额不冒充已全部分配。
- 每版保存生成时的上月基线和当时的来源；正式偏差从**当前有效锁账**读取，方向为“正式实发 − 预估实发”。当前反锁即不再展示该版为有效正式金额。审批附件的偏差则明确为“当前固化试算 − 该版预估”，没有完整预估时留空。分主体核对消费固化的发薪分段，不在导出时重算归属。

## 接线与授权

公开域入口在 `modules.payroll.services.funding`：`list_estimates`、`generate`、`detail`、`export_estimate`、`approval_attachment`、`retry_own_notice`。操作使用 Django 用户上下文及独立 `payroll.*` 权限；普通 PM、PA、PMO 权限不能代替薪资授权。

| 相对 `/api/v1/payroll/funding` 的路径 | CLI 命令（前缀 `payroll.funding.`） | scope |
|---|---|---|
| `GET /estimates?month=YYYY-MM`、`GET /estimates/{estimate_id}` | `list`、`detail` | `payroll:funding:read`（受限，不得由 `all:read` 展开） |
| `POST /estimates`（`month`、UUID `idempotency_key`） | `generate` | `payroll:funding:generate` |
| `POST /estimates/{estimate_id}/export` | `export` | `payroll:funding:export` |
| `POST /approval-attachment`（`month`） | `approval-attachment` | `payroll:salary-approval:export` |
| `POST /notices/{notice_id}/retry` | `retry-notice` | `payroll:funding:retry-notice`（仅本人失败且授权仍有效） |

同人同月同生成键重放原版；新键生成新版本。XLSX 以受控、禁缓存的 JSON 回执携带 `filename`、`sha256`、`audit_id`、`content_base64`；浏览器解码为真实工作簿。CLI 通用执行引用不保存文件、姓名或金额，导出重放仅返回原文件指纹，不重新下载。要获取文件须重新授权导出。

飞书附件仅从 `calculated_salary_snapshot(month)` 出具，封面标注版本、草稿修订和终审关联的 SHA-256 摘要。含分主体汇总、上月实发环比、对各版备资偏差及 58 列；敏感卡证、电话号码等不随附件流转。附件不是银行代发文件，不会向飞书提交或代为批准。在飞书完成终审后按锁账分工另行关联审批。

## 可选金额与待办

`PAYROLL_FORECAST_CONFIG` 默认为 `{}`。下列布尔开关相互独立；未启用不显示，已启用而无权威数则显示待补。不得在此配置单价、费款偏移或推算责任险。

```json
{"employer_social":true,"employer_fund":true,"income_tax":true,"employer_liability":true}
```

单位社保来自已确认、有工资月/费款月映射的五险发布件；单位公积金来自已确认公积金过账；个税使用本次个人代扣的来源；责任险取同月各主体已确认账单净额。所有单位费用都不从个人工资中扣第二次。

Celery Beat 在 `Asia/Shanghai` 每月 8 日 09:00 创建按人按月唯一备资待办；导出审批附件后，按人、工资月、当前试算摘要去重产生回填待办。回填待办同时核对 `payroll.lock_monthly_salary` 和正式锁账配置 `PAYROLL_CLOSE_CONFIG.lock_user_ids`；没有核准执行人时不扩大收件范围，需先完成分工再导出。只对授权账户投递，发送前再次核验授权和审批摘要。仅 `transaction.on_commit` 后入队；工作进程通过 `integration.services.send_hr_user_notice` 发送无金额文字，同一事件沿用同一消息键。默认每轮最多尝试三次；失败保留稳定错误码，默认每 15 分钟巡检恢复遗漏入队。联调可用 `PAYROLL_FUNDING_NOTICE_ATTEMPTS`（1–8，默认 3）、`PAYROLL_FUNDING_RETRY_SECONDS`（1–3600，默认 60）、`PAYROLL_FUNDING_RECOVERY_SECONDS`（60–86400，默认 900）调整重试与巡检；原收件人可显式补发失败事件，不影响已提交的快照或导出审计。
