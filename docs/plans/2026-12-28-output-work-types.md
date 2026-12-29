# MMOS 产出表工作类型统一

产出明细统一使用「项目助理」和「项目经理」两个全称。常规同步拒绝简称，MMOS 1.0 补导自动转换。已入库的明细先核对再修正，遇到疑似重复时跳过冲突组，其他记录继续处理。

## 已确认范围

- **工作类型共 12 项。** 从[现有标准值](../../apps/erp-server/src/modules/annotation/use_cases/output_source_validation.py#L9)移除「助理」「经理」，新增「项目助理」，保留「项目经理」。完整名单为标注、质检、试标、培训、返修、项目经理、项目助理、有产值质检、检查、管理、爬坡、内部质检。
- **常规同步严格校验。** 首次同步和旧表重新同步采用同一规则。进入校验的明细若填「助理」或「经理」，拒绝该行并提示对应全称，不自动转换。
- **MMOS 1.0 历史补导自动转换。** 仅在旧系统专用补导入口，把内部和外部产出中的两个简称转换为对应全称，保留原始字段供追溯。旧表通过常规同步重新读取时，仍须填写全称。
- **已入库的历史明细先核对再修正。** 先核对受影响记录、可能重复的明细和统计变化，再将无冲突的简称改成对应全称。
- **跳过冲突组，继续处理其他记录。** 如果改名后同组明细内容完全相同，保留整组原记录并生成冲突清单，交由人工核实。不得自动删除、合并或覆盖冲突记录。

| 工作类型原值 | 常规同步 | MMOS 1.0 补导（无冲突） | 已入库且无冲突 |
| --- | --- | --- | --- |
| 助理 | 拒绝该行，提示改填「项目助理」 | 转为「项目助理」 | 改为「项目助理」 |
| 经理 | 拒绝该行，提示改填「项目经理」 | 转为「项目经理」 | 改为「项目经理」 |
| 项目助理、项目经理 | 通过工作类型校验 | 保持原值 | 保持原值 |

## 实施顺序

2026-12-28 已确认按本方案开展开发和本地测试。线上变更单独授权。

1. **先验证填报规则。** 在现有产出模块补充回归用例，覆盖四种写法、其余 10 个标准值和其他非法值。调整常规同步的明细校验和[错误提示](../../apps/erp-server/src/modules/annotation/use_cases/output_diagnostics.py#L120)，保留原行定位和错误码，补充对应全称。核对管理端同步详情是否完整显示建议。保持项目汇总行、试标范围、人员类型和岗位权限规则不变。
2. **统一历史数据的转换和判重。** 仅将两个完整匹配的简称映射到全称。MMOS 1.0 内外部补导和已入库数据修正共用这套规则。预检同时比较本批和已入库的同组记录，先匹配来源行，再按转换后的内容查重。为无冲突、疑似重复和重复执行分别补测试。
3. **提供历史修正工具。** 复用现有 Django 管理命令和服务分层。默认只预览，按项目和来源给出影响清单、冲突清单和预计统计变化。显式执行时重新核对预览依据，分组更新，记录修正前后差异。用测试数据验证重复执行、失败恢复和回退。
4. **完成本地验收。** 先验证下方业务场景，再执行产出同步、历史导入、人员关联和经营报表回归。后端运行 Ruff、Pytest、Django 检查及迁移漂移检查。若管理端需要改动，运行 ESLint、TypeScript 和 Vitest，并用内置浏览器检查行级提示。若接口契约变化，同步生成并核对 OpenAPI 和客户端。
5. **上线前核对原表，切换后对账。** 获得相应授权后，先预览实际数据，列出仍在同步且含简称的原表，协调原表改填与新校验生效的时间，避免旧版拒绝「项目助理」或新版拒绝简称。避开同一来源的同步任务，按核对结果处理无冲突记录，再重同步样本并比对明细、工时、产出和报表。

开发与本地验证可以独立交付。修改飞书原表、写入生产数据、提交、合并、推送和部署均需另行授权。

## 历史修正工具用法

在 ERP 后端目录使用 [correct_output_work_types](../../apps/erp-server/src/modules/annotation/management/commands/correct_output_work_types.py)。命令按单个项目处理，需要有效的系统管理员账号。开始前先应用包含 [0177 修正日志表](../../apps/erp-server/src/modules/annotation/migrations/0177_output_work_type_correction.py)的完整迁移。正在同步、等待同步或等待审批的项目需稍后重新预览。

以下命令中的尖括号表示待替换参数。第一条只读取数据，后两条会写入数据库。

```text
python manage.py correct_output_work_types --actor-id <操作人ID> --project-id <项目ID>
python manage.py correct_output_work_types --actor-id <操作人ID> --project-id <项目ID> --apply <fingerprint>
python manage.py correct_output_work_types --actor-id <操作人ID> --project-id <项目ID> --rollback <batch>
```

- 先检查 `pending`、`conflicts` 和 `quality_by_week`。只有预览指纹仍一致时才能执行。涉及尚未解决的行错误时，工具会跳过可能改变错误关联的记录，避免把此前排除的工时重新计入。
- 执行后核对 `applied`、`conflicts`、`failed`，保存批次号 `batch`。预览和执行结果中的质检人数分别表示预计值和按执行后明细重新计算的值，不直接改写已保存的周报。
- 切换期间先处理历史明细，再恢复源表同步。电子表格和文件的行标识包含工作类型，直接重导有重复计入的风险。冲突组保留原值，核实前不要将其当作修正成功。
- 回退只处理指定项目和批次。核对 `restored` 和未恢复的清单。人工填写的项目成员岗位、工作类型及原始历史证据不在批量修正范围内。

## 历史数据核对与回退

- 同批补导有多条记录改期时，一条改期被拒，原日期仍有这条明细。系统会继续检查所有受影响的记录，直到没有新的冲突。预检和写入前都会检查，核对时以写入后的冲突清单为准。
- 同一人多天共用一条参与记录时，回退会逐组校验标签和关联快照，即使某天没有改动标签也需要校验。旧批次缺少快照且仍存在对应参与记录时，该组进入冲突清单，需要人工核对。

- 按项目、来源和日期列出受影响的明细，比较修正前后的记录数、工时、产出量和质检人数。保留原表内容和修正前后的对应关系，便于复核。
- 同一个人同一天在同一来源、同一项目和子项目下各有一行「经理」和「项目经理」时，按[现有多行校验规则](../../apps/erp-server/src/modules/annotation/tests/test_output_multiline.py#L29)核对。若两笔分别是 3 小时和 5 小时，确认独立后保留两行，共 8 小时。若两笔均为 8 小时且改名后其余内容完全一致，跳过两行并列入同一个冲突组。
- 按「已修正」「待核实」「处理失败」分别核对结果。清单列出项目、来源、日期、原行标识、原值、拟改值和冲突原因，便于查回原表。跳过的记录不能算作已修正。
- **保证下次同步能认出原记录。** 一并核对明细的工作类型、标准化字段和[判重依据](../../apps/erp-server/src/modules/annotation/use_cases/output_normalization.py)。多维表保留来源记录 ID。电子表格和文件按现有单行及多行规则核对整组行标识，避免改名后重复入库。同一人同日跨来源的明细不能仅凭名称相同就合并。
- **保留关联。** 同步核对[项目参与记录的工作类型](../../apps/erp-server/src/modules/annotation/use_cases/output_participation.py#L359)和[人员核对记录](../../apps/erp-server/src/modules/annotation/use_cases/personnel_reconciliation.py#L175)。保留人工绑定、原始内容和冲突组的关联，避免产生重复有效记录。
- **回退。** 单组写入失败时撤销该组变更并记录原因。若对账出现无法解释的差异，暂停后续批次。已完成的批次按修正清单逐组核对，锁定相关记录后检查来源版本、最近同步任务、组内成员、行标识和人员关联。只撤销本批改动且状态未变化的字段。若之后发生同步、人工修改或关联变化，整组列入待核实清单。恢复后再次对账。

## 对同步和统计的影响

- [常规同步](../../apps/erp-server/src/modules/annotation/use_cases/output_normalization.py)逐行校验。按[现有同步规则](../../apps/erp-server/src/modules/annotation/use_cases/output_sync.py#L606)，同一批次同时有合格行和错误行时显示部分成功，全部出错时显示失败。
- **旧表重新同步。** 简称行被拒时，原有明细会保留，但[经营周报重算](../../apps/erp-server/src/modules/annotation/use_cases/operations/aggregation.py#L258)可能排除对应的旧工时。电子表格和文件若无法定位被拒行，[系统会按日期匹配](../../apps/erp-server/src/modules/annotation/use_cases/output_type_rejections.py#L113)，可能影响同项目、同来源、同日未成功更新的其他旧明细。建议切换前核对仍在同步的原表。
- **旧系统历史补导。** 建议读取[内部](../../apps/erp-server/src/modules/annotation/use_cases/feishu_historical_output_import.py#L830)和[外部](../../apps/erp-server/src/modules/annotation/use_cases/feishu_historical_output_import.py#L1082)产出后，先按全称预检，再写入无冲突的记录。现有补导[按来源记录标识更新明细](../../apps/erp-server/src/modules/annotation/use_cases/feishu_historical_output_import.py#L1572)。预检和写入时都要把本批与库中同组明细一起核对，同一来源记录只算一条，防止单独补导某一行时覆盖待核实的记录。
- **质检人数。** [周报公式 20](../superpowers/specs/2026-10-26-operating-dashboard-source-r27.md#L389)和[字段映射 W38](../adr/operating-dashboard-data-mapping.md#L94)明确将「项目助理」计入质检人数。本次名称调整沿用这项规则。[现有实现](../../apps/erp-server/src/modules/annotation/use_cases/operations/aggregation.py#L241)统计「质检」「有产值质检」「项目助理」，[内部和外部人员分别去重](../../apps/erp-server/src/modules/annotation/use_cases/operations/aggregation.py#L217)后相加。[项目助理和项目经理出勤人天](../../apps/erp-server/src/modules/annotation/use_cases/operations/aggregation.py#L277)按人事岗位计算。

以上来自需求文档和代码核对，尚未核查线上简称记录数量、重复情况及实际报表变化。

## 验收标准

1. 常规同步在同一批次提交上述四种写法，确保其他字段均合法、各行互不重复。两行全称通过，两行简称分别提示应填的全称。
2. 仅提交简称行，确认同步失败且没有自动转换。改填全称后重试，确认可正常接收。
3. 选取一条曾成功同步的「助理」明细，先按原样重试，再改为「项目助理」同步。核对报错、旧记录和报表变化，确保改正后同一笔工时只统计一次。[工作类型参与判重](../../apps/erp-server/src/modules/annotation/use_cases/output_normalization.py)，需分别验证飞书多维表格、电子表格和文件导入。
4. 同一批历史数据包含一个冲突组和一条独立的「助理」记录。冲突组原样保留并列入清单，独立记录改为「项目助理」。再次执行时已修正项不重复处理，未解决的冲突仍可查到，工时与产出总量不变。
5. 分别用无冲突的内部和外部产出补导两次，第二次使用新批次。核对明细和参与记录只显示全称，原始字段保留简称，记录数、工时和产出量均不增加。再单独补导冲突组中的一行，确认整组仍在清单中，原记录、工时与关联不变。
6. 重算同一项目同一周的质检人数。若某位内部员工当周只填「助理」，改为「项目助理」后应新增 1 人。若该员工当周已有「质检」记录，仍只计 1 人。
7. 模拟写入中断，确认失败组未留下部分修改。已修正且未发生后续变动的组可以按批次恢复。即使工时和全称相同，[后续同步也会更新来源信息](../../apps/erp-server/src/modules/annotation/use_cases/output_sync.py#L550)，因此回退时要跳过已再次同步的组。
