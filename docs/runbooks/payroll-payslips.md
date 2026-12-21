# 工资条与发薪表操作手册（2.17.1 §5.4、§9）

## 出具和更正

1. 在「每月工资条」选择工资月。试算预览仅展示过滤后的员工内容，不可导出或登记。下载审批附件、报税资料或历史文件不会触发归档。两种终审接入方式见[月薪核对归档](payroll-monthly-close.md)。
2. 归档提交后自动生成首版。每人每月从 V1 开始编号。更正后逐人比较十组过滤结果，哪怕实发相同，展示明细变化也会出新版。只有内部差额或其他隐藏字段变化时，保留原版和原送达记录。首次归档没有人工生成步骤。
3. 台账可按部门、员工编号或姓名、在职状态筛选，包含离职人员。员工版隐藏空组、零值、未变动时的变动组与变动后标准、AS、完整卡证号、电话和内部备注。内部核对另行展示 AS、核准原因和办理记录。个人更正说明只列本人变化的分组。
4. 单人导出 PDF 或 PNG，整月或指定部门可导出 ZIP 或汇总明细 Excel。只有个人文件或 ZIP 成功进入下载响应后才标为已导出。人事另行送达，逐人登记送达、异议和处理结果。系统不向员工自动推送。
5. 按个人工资条版本号查询历史。旧版只读，新版从待导出开始。原版已经送达的人员须重新送达并登记。未变化者沿用原记录。当前版本有生成失败时核对人员和原因，用 `payroll.payslips.retry-generation` 或页面重试失败项。重复回执或重试均不改写已出具版本。

## 权限与下载

| 独立业务权限 | 服务允许的范围 |
| --- | --- |
| `payroll.view_payslips` | 个人台账、试算与正式版脱敏预览，含历史版本 |
| `payroll.manage_payslips` | 内部核对、失败重试、登记送达和异议 |
| `payroll.export_payslips` | 个人文件、批量 ZIP 和工资条汇总明细 Excel |
| `payroll.view_payslip_summary` | 固定整月人数、状态数量及 AU、BA、BB 合计，无个人明细和下载 |
| `payroll.export_salary_bank` | 授权发薪主体的核对、正式导出、历史重导与下载 |

旧合并权限 `payroll.export_salary_settlement` 不再授予明文导出。旧报税任务与缺少主体的旧发薪文件不可下载或重试。文件任务只归申请人，申请、生成、重试和下载均核对当前权限与范围，下载前校验版本及文件 SHA-256。文件接口返回私有附件，不提供公开存储地址。

## 核对发薪表

1. 选择工资月、发薪主体和批次版本。页面和 `payroll.settlement.bank-options` 只返回获授权的主体和卡号尾四位。核对人数、逐人实发及 BB 合计，检查缺卡、缺银行、主体不唯一和金额不符的提示。
2. 通过 `payroll.settlement.export` 或页面确认。导出以人员 ID 区分同名员工。每个主体单独生成一个 Excel，仅含人员姓名、银行、卡号、金额。完整卡号为文本，金额取 BB 数值并显示两位小数。旧的 `PAYROLL_FINAL_EXPORT_CONFIG` 不再改变文件格式。
3. 对历史归档，明确选择原版本并重新申请。服务仅使用原归档发薪卡，不回查当前卡，不新建发放记录。重新申请和下载均留存操作人、时间、主体、工资月、批次、人数、金额总计、文件指纹和结果。下载不代表实际到账。
4. 发薪导出路径为 `/api/v1/payroll/payslips/settlements`，工资条文件为 `/api/v1/payroll/payslips/exports`。提交后按任务号查询状态。报税底表改走[独立流程](payroll-tax-filings.md)。

## 文件、重试与审计

- Celery 任务 `payroll.render_payroll_export` 只收任务 ID，在事务提交后投递。任务有行锁、租约及最多三次构建尝试。当前归档失效或撤销授权时，原任务停止发布和下载。
- Web/worker 使用相同的私有 Django Storage 和 `PAYROLL_CLOSE_ENCRYPTION_KEYS`/`PAYROLL_CLOSE_ACTIVE_KEY`。文件加密使用此密钥环按用途派生的密钥，与归档身份密文区分；不要移除仍需读取的旧版本。对象根前缀 `private/payroll-files/` 下仅存随机名密文，不应开放目录列出或公共读。失败后未发布的密文由清理和对象生命周期策略兜底。不要在工单、群聊或普通日志中粘贴密钥或薪资文件。
- 服务器镜像构建时安装 `fonts-noto-cjk`，运行时不联网。Windows 开发可使用系统微软雅黑或宋体；如需指定离线字体，用 `PAYROLL_PAYSLIP_FONT_PATH` 指向受信的本地 TTF/OTF/TTC（指定的 TTC 采用第一个字面）。缺字不会降级到方框字。PDF 嵌入与 PNG 相同的字形图，不要求阅读端装中文字体；该版本为图像 PDF，不用于文本搜索。
- 出现 `BROKER_UNAVAILABLE` 时检查消息队列，`ENCRYPTION_UNAVAILABLE` 检查归档密钥环，`FONT_UNAVAILABLE` 和 `FONT_MISSING_GLYPH` 检查工作进程字体。出现 `CLOSE_OR_CONFIG_CHANGED` 时重新核对归档和发薪范围。超大工资条文件按部门导出。重试原任务不会生成个人新版或重复签收。
- 薪资专用审计记录操作者、北京时间、任务/版本、范围和文件指纹。生成、导出、登记、异议和处理记录通过权限接口查询；不可改写的出具快照、办理事件和下载审计不得用 SQL 原位修复。已成功下载至本机的副本无法远程撤回，使用者须按财务资料保管规则处理。

## 核验证据范围

定向用例位于 `apps/erp-server/src/modules/payroll/tests/test_payslip_{files,lifecycle}.py` 与 `apps/web-admin/src/features/payroll/payslips/PayslipsPage.test.tsx`，包含真正文件解析、合成锁账密文、权限隔离、更正、送达和并发。它们不提供真实终审、财务样板签认、TOS 联调、浏览器实际验收或真实发薪证据。
