# 个税结果核对、重核与更正

适用 MMOS 2.17.1 修订 39 第 4.5、5.2、5.6、6.3、6.4 和 13 节。先在[报税准备](payroll-tax-filings.md)核对收入分项。税务系统返回结果后，财务在月薪试算中选择「上传个税结果/公积金表」。以人员 ID 和工资归属月汇总个税，每人保留一条算薪记录。发薪主体、报税主体和缴存主体可以不同。

## 权限和主体范围

- 上传、选择人员或分项、逐笔复核需要 `payroll.manage_statutory_imports`。确认入账需要 `payroll.confirm_statutory_imports`。确认更正还需要 `payroll.correct_statutory_tax`。各操作均沿用全量试算查看等既有依赖。报税准备、下载底表和确认个税结果各自授权。
- 列表和详情按当前用户的 `TAX` 主体范围过滤，跨批关联税单只展示有权查看的主体。未设置主体限制时沿用业务权限范围。含个税的混合批次检查实际报税主体，纯公积金批次沿用缴存权限。
- 撤销操作权限或收窄主体范围后，重新打开列表、详情或重放上传、复核、确认请求均以当前权限为准。已确认的税额和审计记录保留。失去管理权但仍有确认权的用户可在核准范围内查看和确认，不能继续上传或复核。

## 导入与核对

考勤已封口、工资月可编辑、申报主体启用后，按同一主体、工资归属月和实际费款月上传一份或多份结果表。默认费款月为工资月 M。已核准偏移配置可使用 M+1，同一人各主体的月份须一致。误传四类收入底表会提示「这是报税底表，请选择含应补退税额的个税结果表」，原个税和来源保持不变。

| 结果表 | 人员及收入依据 | 应补退税额 |
| --- | --- | --- |
| A，52 列 `.xls` | B 姓名和 D 完整证件号码。跳过第 8 行编号及末尾签章、监制两行。多个可选分项时由财务按原件选择 | AY，单个 `-` 按零 |
| B1，35 列 `.xlsx` | B 姓名和 D 完整证件号码，对应工资薪金 | AG |
| B2，11 列 `.xlsx` | 未明新域，同月非连续劳务，B 姓名、D 劳务报酬、E 所得项目 | I |
| B3，17 列 `.xlsx` | 未明新域，同月连续劳务，B 姓名、D 所得项目、E 劳务报酬 | O |

1. A、B1 缺证件号或姓名不符时，核对原件后重新上传。A 表在同主体有多个可选税类或项目时，按原件选择本行对应的已核分项。B2、B3 自助导入须有财务确认的有效申报版本。默认税类 J 为工资薪金的员工也可能有劳务分项。
2. B2、B3 先检查主体、月份、劳务类型、姓名和所得项目。重名时逐个核对工号、证件尾号、申报分项金额和整月 AU，选择人员并填写依据。金额相同也须核对人员。分项缺失、申报过期、身份不完整或金额不符时，先补正再重验。
3. 同时核对本张劳务收入和本人全月收入。只有一项未拆分劳务收入时，结果表报酬等于 AU。多项收入时，报酬等于对应分项，各主体普通收入加单报补偿等于 AU。工资 8,000 元和劳务 4,000 元、AU 12,000 元时，劳务表填 4,000 元。若工资变为 7,900 元而 AU 仍为 12,000 元，整月收入差额显示 −100.00，暂停回填。
4. 税单可以分批到达，先到的税单可按已确认的申报收入核验。对同人多张税单，查看来源、主体、项目、收入和税额，按真实依据选择「合并汇总」或「分拆核对」，逐行提交复核。单报补偿已包含在同主体税单中时，明确核对后选择「合并汇总」。若补偿有独立税额，按原件分拆核对，不能用申报金额估算税额或重复扣减 AU。
5. 确认后每个有效分项只计一次。比如一张退税 −12.35 元，另一张补税 19.73 元，AV 为 7.38 元。各主体、税类保留各自实际代扣。税单未核齐时整月 AV 待核，不能用零或豁免覆盖已有税单。AU 超过 5,000 元而 AV 为空会触发强预警。发薪、归档和正式工资条仍执行第 5.2 节校验。

## 申报变更后的原件重核

收入、主体、所得项目或补偿拆分发生变化时，先确认新的申报版本。即使 AU 保持不变，原版本的税单和豁免也不会自动带到新版。已归档月份先按审批办理反锁，旧版仍从各自快照读取。

- 原件内容未变时，从普通上传入口再次提交同一文件。仅同工资月、费款月、报税主体、结果模板和人员的已变更申报版本可以重核。按「申报分项已变更，请核对原税单」的提示核实并填写依据后重新确认。多人原件内未改版的行标为「保留原单」，不重复计入本批合计。
- 原件报酬、项目或人员已与申报不符时，取得匹配的结果表后重验。同一申报版本重复上传同一文件、或换文件重复认领同一分项，均不能增加 AV。
- 批次显示名单、配置或工资已变化时，重新上传检查。确认前再次检查申报版本和已确认的关联税单。未通过时保留原批次和原始证据。

## 更正已确认的税额

1. 核对当前有效原件、反锁审批和草稿 `revision`。首次归档前更正时 `corrects_version=0`，反锁后传最近归档的工资版本号。保留同一人、主体、工资月、费款月和有效申报分项。
2. 从更正入口提交新税单。使用来源白名单时，将新文件 SHA-256 加入该期间 `source_sha256`，在 `tax_replaces` 中用新文件摘要指向当前有效原件摘要。仅替换有变化的原件。自助导入按有效分项核对当前原件。分项本身已变更时按上一节重核。
3. 上传调用 `POST /api/v1/payroll/statutory-batches/stage`，传 `corrects_version`。如需复核，调用 `POST /api/v1/payroll/statutory-batches/{batch_id}/review`。确认调用 `POST /api/v1/payroll/statutory-batches/{batch_id}/confirm`，提交最新 `expected_version`、`corrects_version`、`expected_draft_revision` 及 `idempotency_key`。对应 CLI 为 `payroll.statutory.stage`、`payroll.statutory.review`、`payroll.statutory.confirm`，确认命令使用 Session 敏感操作确认。
4. 每次更正在事务内追溯至被替代行，仅当前有效后继计入 AV。并发竞争同一前件时仅一方成功。完成后重新试算、核对并按审批流程归档。公积金和历史按工作日分段的税单不支持此更正入口。

## 已有整月及分段批次

没有确认过申报版本的旧批次继续核验原依据。人员本月已有申报版本后，即使该版本已失效，也不能回退到原有整月或分段税额。

- 整月白名单配置在 `PAYROLL_STATUTORY_IMPORT_CONFIG.periods` 中核对 `kind=TAX`、`entity_id`、`salary_month`、`fee_month`、`payroll_entity_ids`、`source_ref` 和 `source_sha256`。B1 取工资薪金，B2、B3 取对应劳务类型。旧 A 原件可用 `tax_types` 按文件摘要声明税类。批次、版本、实际费款月和更正谱系可追溯。迁移 `0040_whole_tax_revisions` 以前缺少冻结依据的原件仍待核实。
- 历史整月税单按报税切点检查连续且唯一有效的工资档案。`NEW_ENTITY` 与 `MONTH_END` 取工资月末，`PAY_DATE` 取核准的发薪日。`PAYROLL_PROFILE` 使用该版主体，其他归属按 `version_entities` 逐一绑定。发薪继续按最新合同及明确的档案覆盖值执行。
- 历史分段方案通过 `PAYROLL_CLOSE_CONFIG.periods[工资月]` 的 `source_ref`、`tax.switch=EFFECTIVE_DATE_SPLIT`、`tax.allocation=CONFIRMED_WORKDAY_WEIGHTS` 核准。核对企业日历、有效版本、各段工作日权重和计薪天数合计 O。工资按最大余数法分到分，实际税额按原件记录。整月和历史分段事实按工资月和费款月互斥。
- 分段或整月批次遇到证件、原件、月份、税类、分配依据或 AU 失效时，当前结果待核，旧凭据只读。旧整月在更正后使用 `previous_batch` 和 `lineage` 保留谱系。不要在日志、配置示例或工单中粘贴真实证件、原件或工资明细。

## 升级与验证

完整执行 Django 迁移图。`0051_tax_filing` 建立申报版本，`0052_filed_tax_results` 关联分项、结果行、更正前件和豁免，`0053_reverified_tax_sources` 保留原件重核链。历史记录保持原状。出现重核链后，同一摘要可能有多个已确认版本，不能直接回滚到旧版全局唯一约束。

试算经 `confirmed_deduction_context` 读取有效结果，`source_refs.tax_filing` 标识申报版本，`source_refs.tax` 标识税单来源，`source_refs.tax_fee_month` 标识实际费款月。按主体和税类保留已确认收入及实际代扣。旧分段读口 `split_tax.confirmed_tax_parts` 仅用于旧台账。

使用独立 PostgreSQL、Redis 和测试 Storage，在 `apps/erp-server` 执行以下回归。测试使用合成原件及测试人员，真实税单和浏览器验收另行记录。

```sh
pytest src/modules/payroll/tests/test_filed_tax_results.py \
  src/modules/payroll/tests/test_statutory_batches.py \
  src/modules/payroll/tests/test_statutory_import.py \
  src/modules/payroll/tests/test_split_tax.py \
  src/modules/payroll/tests/test_split_tax_classes.py \
  src/modules/payroll/tests/test_split_tax_evidence.py \
  src/modules/payroll/tests/test_whole_tax_revisions.py
```
