# 整月、分段税单与反锁更正

适用 2.17 §4.5、§5.2、§6.3/6.4、§13。财务用已核原件确认整月个税，或按不同子期的实际报税主体和税类分别确认税单。发薪主体和报税主体可以不同。切点或归属待核时，保持税单待确认。

## 分段税单入账前核对

1. `PAYROLL_CLOSE_CONFIG.periods[工资月]` 要有非空 `source_ref`。其中 `tax.switch` 为 `EFFECTIVE_DATE_SPLIT`、`tax.allocation` 为 `CONFIRMED_WORKDAY_WEIGHTS`。`tax.basis=PAYROLL_PROFILE` 表示使用逐版的发薪档案主体；若核准按 `TAX`、`CONTRACT` 或 `INSURANCE` 归属，则 `tax.version_entities` 必须逐一绑定**有效工资档案版本主键 → 报税主体 ID**，不比较公司简称。`bank` 有独立策略，不用于匹配税单。不要把生产人员或金额写入配置示例或日志。
2. `PAYROLL_STATUTORY_IMPORT_CONFIG.periods` 中每个主体各有 `kind=TAX`、`entity_id`、`salary_month`、`fee_month`、`payroll_entity_ids`、`source_ref` 和核准的 `source_sha256`。工资月 M 只可映射到实际费款月 M 或 M+1；同人的各段必须使用**相同的一对月份**。两个报税主体共用发薪主体时，只有生效日分拆策略明确、费款月相同、逐版匹配到正确主体才可确认。相同文件字节不能被两份清单认领。
3. 考勤已封口，工资版本、企业日历覆盖完整，主体启用，扣款前收入可精确得到 AU。采用核准工作日权重；若缺勤，则需计薪侧另行核准的逐版本实际计薪天数，版本、每段区间和合计 O 均须对上。月 AU 用最大余数法分到分；**分的是报税工资，不是税额**。同一主体内多税类而无唯一匹配、缺身份、未知权重或全月零分母均不能猜测。普通缺考勤的人不会因上传税单被加入候选名单。

## 财务操作与结果

沿用原「月薪试算 → 薪税导入」。有 `payroll.manage_statutory_imports` 的人员按主体分别上传预检；有 `payroll.confirm_statutory_imports` 的人员逐批确认。两项都要求试算查看和全量数据范围。反复提交同一确认不会增加事实；撤权后即使重放相同幂等键也不得读取或执行。

- A/B1 核对原件的完整证件、姓名、来源主体以及当期档案，B1 还要求工资薪金税类。B2/B3 没有证件列，只能在本主体、对应税类的已核候选内比较**该段工资**；同名候选必须由财务凭已有工号、证件尾号、段工资进行复核。上传的全月工资不能替代分段依据。
- **同主体、同税类、多来源**：把不同来源一起预检，逐行明确合并。同一来源内同一人重复，不能通过合并放行。**不同主体或同主体不同税类**：按「主体＋税类」分别预检、分别确认，不点合并。B1/B2/B3 的固定模板分别对应工资薪金／非连续劳务／连续劳务。A 表无税类列；某人同一主体有多个税类时，须在该 `TAX` 期间的 `tax_types` 中用文件 SHA-256 指定 `WAGES_SALARIES`、`NON_CONTINUOUS_LABOR` 或 `CONTINUOUS_LABOR`。不能给混合税类的 A 文件整体贴一个标签，应由财务提供可证明归属的分税类文件。每次确认在同一事务内认领来源、记录不可变分段、更新草稿并写脱敏审计。
- 示例（合成）：工资月 2026-12、费款月 2027-01，整月 AU 2,100.01，两个主体的工作日数分别为 10、11，段工资为 1,000.00、1,100.01。第一张税单实际退税 −12.35，第二张实际补税 19.73。仅确认一张时，整月 AV **未知**，不得填零、据此计算 BB 或以豁免覆盖；两张齐全后 AV 为 **7.38**，报税底表分别保留 **−12.35、19.73**，不把 7.38 再按天数重分。
- 已确认的分段税单遇到原件、月份、AU、有效版本、主体或分配依据变化时，原批次保留，当前 AV 待核。整月 TAX 与分段事实继续在同人的工资月和费款月互斥。

## 普通整月税单与归属切点

财务按工资月、费款月和报税主体列出 `TAX` 原件指纹与 `source_ref`。整月 B1 冻结工资薪金，B2 冻结非连续劳务，B3 冻结连续劳务。A 按核准的身份、归属和原件税类匹配。确认时保存完整证件的带密钥摘要、税类、主体归属依据与实际税额。B2/B3 还保存原件的整月报酬。税单批次 ID、确认版本和费款月进入工资快照的 `source_refs.tax`，原件 SHA-256 可在该批次查到。

`NEW_ENTITY` 与 `MONTH_END` 采用工资月末有效档案。`PAY_DATE` 采用当月政策中 `pay_date` 当天有效档案，发薪日可跨月。名册和正式报税底表都检查从本月在职起点到该切点的连续、唯一有效版本。旧主体到日、新主体次日接续时，可由新主体申报整个工资月。`PAYROLL_PROFILE` 使用该版发薪主体；其他主体口径使用该版的 `version_entities` 绑定。没有核准切点时，只允许整期发薪主体和税类均稳定的普通名册匹配。分段申报仍使用上节的实际分段工资和逐段税单。

试算、固化及锁账复核当前证件、税类、归属版本、费款月、核定依据和已认领的原件。劳务原件还须与当前 AU 相符。任一项失效后，当前 AV、BB 待核，原税单保留占用。迁移 `0040_whole_tax_revisions` 不凭当前档案回填历史证件和税类，缺少冻结依据的历史整月过账也按待核处理；已锁账版本继续从自己的快照读取。

## 首锁前与反锁后更正整月税单

1. 若已锁账，在月薪关账中核实原锁账版和更正审批，按原有权限反锁并办理已核变更；若尚未首次锁账而当期已确认整月税单失效，直接在当前未锁草稿办理。记录关账台返回的工资草稿 `revision`。例如 V1 以 7,000 元申报，补发后 AU 为 7,200 元，V1 原件和工资快照仍可追溯。
2. 财务将**新原件**列入同工资月、同费款月、同报税主体的 `TAX` 来源清单，并在该期间 `tax_replaces` 中按 `{新原件SHA256: 当前有效被替代原件SHA256}` 明确逐张替代关系（含单张原件）。按正常模板上传，调用 `POST /api/v1/payroll/statutory-batches/stage` 时传查询参数 `corrects_version`（已反锁传最近实际锁账版号 `1/2/…`，首次锁账前显式更正传 `0`）。上传人需要 `payroll.manage_statutory_imports`。多张原件合并时只上传变动新件，未替代的当前有效旧件由服务端复核沿用。
3. 确认人须同时有全量试算查看、`payroll.confirm_statutory_imports` 和 `payroll.correct_statutory_tax`。调用原确认端点 `POST /api/v1/payroll/statutory-batches/{batch_id}/confirm`，提交批次的 `expected_version`、`corrects_version`、当前 `expected_draft_revision` 和 `idempotency_key`。CLI 的 `payroll.statutory.stage` 与 `payroll.statutory.confirm` 支持同名参数，后者沿用 Session 敏感操作确认。原件、草稿或被更正版本变化时重新核对；重放相同请求须保有确认与更正权限。
4. 确认在同一事务内认领新文件、按前序批次单链追加后继事实与行谱系（`previous_batch` + `lineage`）、记录草稿修订与反锁回执、更新草稿并写脱敏审计。未重锁前再次发生合法变更的，可针对最新生效原件和最新草稿修订继续追加后继，并发竞争同一前件时仅一方成功。重新固化、走终审、锁账后，报税底表使用最新后继修订的主体、税类、费款月和合并金额，历史锁账版仍引用各自快照原件。

本入口限整月替代。分段税单、公积金、跨人、跨主体或改换费款月需要另行核对。普通上传、重复文件、旧工资版本和已有税单的豁免均不能用于替换。

## 消费与验证

`split_tax.confirmed_tax_parts(month, person_ids)` 是薪资模块的内部读口。只有完整且当前有效的记录才提供 `av`、`by_part`（`(主体 ID, 中文税类)` → 实际税额）、`by_entity`（主体内税类合计）、`expected_au` 和 `fee_month`（`YYYY-MM`，冻结到 `source_refs.tax_fee_month`）。部分或失效时，`av=None`、两个映射均为空，返回固定 `issue` 和不含金额的 `source_ref`。`confirmed_segment_people(month)` 包含已有任一不可变分段事实的人员，只用于名单，不能当作税额已齐。普通整月税单使用 `confirmed_deduction_context` 中的 `whole_tax` 与同一对复合键。0039 只给存在同一主体多税类的计划记录 `expected_parts`，不改写 0036 原件；有复合键事实时不得降级到不认识税类的数据库版本。

同一合成主体的示例：工资薪金税单实际 −4.02、非连续劳务税单实际 19.73，整月 AV 为 15.71；报税底表两行写 −4.02 和 19.73，不把主体合计 15.71 发给任何一个税类。

在独立 PostgreSQL、Redis、测试 Storage 环境运行 `pytest src/modules/payroll/tests/test_split_tax.py src/modules/payroll/tests/test_split_tax_classes.py src/modules/payroll/tests/test_split_tax_evidence.py src/modules/payroll/tests/test_whole_tax_revisions.py src/modules/payroll/tests/test_statutory_batches.py src/modules/payroll/tests/test_statutory_import.py`（工作目录 `apps/erp-server`）。该验证覆盖合成文件和数据库事务，不代表真实税单、财务签认、浏览器验收或生产联调。
