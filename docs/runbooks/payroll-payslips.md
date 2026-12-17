# 工资条与正式底表操作手册（2.17 §5.4、§9）

本页说明程序的边界及故障处理，不是财务样板、真实联调记录或上线签认。

## 出具和更正

1. 在「每月工资条」选工资归属月。只有当前已锁账版本可出具、预览员工版或下载。锁账事务写入逐人资格、比较指纹和变动组，不创建文件、不发通知。反锁期间只能由有权限的人内部查历史。
2. 点击「生成待出具工资条」。V1 出具全员；重锁后默认只更正变动人员并保留未变者已出具的版本及办理状态。新增人员按当前核准明细出具；已不在批次中的人员不再列入发放范围。若上版未出具且本版未变，可明确选择「按全员出具」。即使反复点击，同一人同一锁账版本最多一份。
3. 在个人台账按部门、员工编号或姓名、在职状态筛选，可处理离职人员。员工版只含十组白名单项，隐藏零/空明细、空组、无变动时的变动组及变动后标准；不含 A/B/D、AS、完整卡证、电话、单位成本或内部备注。卡号尾四位按文本保留（例如以零开头的尾号）。内部核对另行授权，展示 AS、更正依据和办理记录。为避免把别人的情况写进员工文件，员工版更正说明来自本人工资条变动组，不透传内部原因。
4. 单人选择 PDF 或 PNG；整月/指定部门选择 ZIP（每人单独文件，附明细 Excel）或仅汇总明细 Excel。Excel 明细也是个人级文件，不是财务的「全月汇总」权限。文件生成成功不等于已下载；个人文件或 ZIP 成功进入受控下载响应后才记「已导出」。随后登记线下送达，可追加异议和处理结果，不自动声称员工签收。
5. 在内部核对输入历史锁账版本号，可查旧版和当时的送达记录；没有旧版文件下载、覆盖或历史状态更改入口。批量导出不会静默跳过未生成的工资条。员工自助、飞书直推、银行代发和政务申报均不在本期。

## 权限与下载

| 独立业务权限 | 服务允许的范围 |
| --- | --- |
| `payroll.view_payslips` | 个人台账、当前脱敏员工版预览；不含内部 AS、生成、下载或办理 |
| `payroll.manage_payslips` | 生成、内部核对与历史查验、登记送达与线下异议；不授予文件下载 |
| `payroll.export_payslips` | 个人文件、批量 ZIP、工资条汇总明细 Excel；不解密发薪卡或证件 |
| `payroll.view_payslip_summary` | 固定整月的总人数、状态数量、AU/BA/BB 合计，无个人列表、筛选下钻或文件下载 |
| `payroll.export_salary_settlement` | 按财务核准模板受控出表和下载；不代替工资条权限 |

权限均经 IAM 当前账号、授权依赖和全量数据范围复核。文件任务属于申请人；其他账号即使有同类权限也要重新申请。`/api/v1/payroll/payslips/exports` 与 `/settlements` 分别服务两类文件；`POST` 返回任务号，`GET /{job_id}` 查询状态，`GET /{job_id}/download` 返回 `application/octet-stream` 附件和 `private, no-store`。没有通用媒体 URL。下载前重新检查权限、当前锁账版本、出具版本/核准配置以及文件 SHA-256。

CLI 命令前缀为 `payroll.payslips.*`、`payroll.settlement.*`；先用目录查看参数。写入需 UUID 幂等键；同一用户同一版本用同键不同请求会被拒绝。CLI 回执只保存领域回执 ID，不保存工资、文件、证件或异议正文。申请/重试和只读下载使用不同 scope，均不绕过业务权限。

## 正式底表配置（无生产默认）

由财务交付固定表头、列顺序、拆文件/拆 Sheet 方式、主体与税类分摊样板后，运维经既有配置渠道设置 `PAYROLL_FINAL_EXPORT_CONFIG`（Django 字典或环境变量 JSON）。根对象可分别提供 `BANK` 和 `TAX`，未配置的一类单独阻断。不要照抄测试配置作为生产值。

| 每类配置键 | 约束 |
| --- | --- |
| `approval_ref` | 非空财务样板核准依据；变更依据或模板后须重新申请任务 |
| `layout` | `FILES`：各分组生成独立 xlsx 并装入 ZIP；`SHEETS`：一个 xlsx 内分工作表 |
| `fields` | 按核准顺序列出的 `{key, title}` 数组，键和表头均不能重复，未知字段拒绝 |
| `templates`（可选） | 用另一份完整 `fields` 覆盖某一分组：发薪键为十进制主体 ID；报税键为 `主体ID:工资薪金`、`主体ID:连续劳务` 或 `主体ID:非连续劳务` |

共同支持的字段键为 `employee_no`、`name`、`department`、`month`、`entity_id`、`entity_name`。BANK 还可用 `bank_number`、`bank_name`、`branch_name`、`phone`、`BB`，至少包含冻结卡号、开户银行和实发金额。TAX 还可用 `tax_type`、`document_number`、`phone`、`AU`、`AV`、`AW`、`AX`、`AY`、`AZ`、`BA`，至少包含完整文本证件、报税工资和五项代扣。

不通过表内姓名或当日主库推断归属。每人每类都要求锁账行的 `settlement_allocations`；发薪按发薪主体，报税按报税主体和三类报税类型，每人各分段金额之和必与锁账列一致。身份字段只来自经独立权限解密的锁账行；银行/支行取锁账冻结值。不按银行卡常用顺序在导出时重选。Excel 文本字段显式写文本，保留前导零、护照与卡号精度，不把以等号开头的文本解析为公式。

## 文件、重试与审计

- Celery 任务 `payroll.render_payroll_export` 只收任务 ID，在事务提交后投递。任务有行锁、租约及最多三次构建尝试。生成过程中反锁、重锁、撤销授权或核准模板改变时，不发布或不再下载旧文件。
- Web/worker 使用相同的私有 Django Storage 和 `PAYROLL_CLOSE_ENCRYPTION_KEYS`/`PAYROLL_CLOSE_ACTIVE_KEY`。文件加密使用此密钥环按用途派生的密钥，与归档身份密文区分；不要移除仍需读取的旧版本。对象根前缀 `private/payroll-files/` 下仅存随机名密文，不应开放目录列出或公共读。失败后未发布的密文由清理和对象生命周期策略兜底。不要在工单、群聊或普通日志中粘贴密钥或薪资文件。
- 服务器镜像构建时安装 `fonts-noto-cjk`，运行时不联网。Windows 开发可使用系统微软雅黑或宋体；如需指定离线字体，用 `PAYROLL_PAYSLIP_FONT_PATH` 指向受信的本地 TTF/OTF/TTC（指定的 TTC 采用第一个字面）。缺字不会降级到方框字。PDF 嵌入与 PNG 相同的字形图，不要求阅读端装中文字体；该版本为图像 PDF，不用于文本搜索。
- 故障处理：`BROKER_UNAVAILABLE` 检查 broker；`ENCRYPTION_UNAVAILABLE` 检查归档密钥环；`FONT_UNAVAILABLE`/`FONT_MISSING_GLYPH` 检查 worker 本地字体；`MISSING_ALLOCATION`/`INCOMPLETE_ALLOCATION`/`UNBALANCED_ALLOCATION` 复核锁账分摊，不按总额补差；`CLOSE_OR_CONFIG_CHANGED` 核对当前锁账和财务配置，重新申请；`EXPORT_TOO_LARGE` 按部门导出。临时存储故障可重试原任务。最多三次构建后需查明原因再申请，重试不会新建个人工资条或重复签收。
- 薪资专用审计记录操作者、北京时间、任务/版本、范围和文件指纹。生成、导出、登记、异议和处理记录通过权限接口查询；不可改写的出具快照、办理事件和下载审计不得用 SQL 原位修复。已成功下载至本机的副本无法远程撤回，使用者须按财务资料保管规则处理。

## 核验证据范围

定向用例位于 `apps/erp-server/src/modules/payroll/tests/test_payslip_{files,lifecycle}.py` 与 `apps/web-admin/src/features/payroll/payslips/PayslipsPage.test.tsx`，包含真正文件解析、合成锁账密文、权限隔离、更正、送达和并发。它们不提供真实终审、财务样板签认、TOS 联调、浏览器实际验收或真实发薪证据。
