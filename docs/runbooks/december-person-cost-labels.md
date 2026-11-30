# 2026 年 12 月人员成本切换

适用于 MMOS 2.5.1 的 12 月 7 日内测。以下命令在已部署版本的 ERP 后端运行，使用与业务服务相同的环境配置。来源为已审批交付文档指定的两张飞书只读视图。[交付文档](https://zx6w57w0j34.feishu.cn/docx/ArcEd9j3sotlLVxqNwGcN2Y7npb)

## 12 月 7 日前准备

1. 应用本版本的 Django 迁移。核对 HR 飞书应用可读人员主库和成本薪资范围两个视图，人员主库已配置在 `FEISHU_PERSONNEL_SOURCE` 中。
2. 在现有权限管理中核对人事、财务、PMO 角色。按各角色原有人员范围授权“维护人员月度成本标签”（`hr.maintain_monthly_cost_label`）。人员详情要求该人员同时位于查看人员与维护标签两个授权范围内。
3. 分别预检两张表。预检只读取来源并报告有效行数及异常数。

```shell
python manage.py import_december_cost_labels --source rates
python manage.py import_december_cost_labels --source people
```

4. 确认能识别 16 项日成本标准，按工号核对人员关联，再冻结两份来源。保存命令返回的批次号。**人员快照必须在北京时间 2026-12-07 00:00 前读取完毕。** 保留切换使用的批次号，异常重试时使用同一份输入。

```shell
python manage.py import_december_cost_labels --source rates --capture
python manage.py import_december_cost_labels --source people --capture
python manage.py import_december_cost_labels --issues <批次号>
```

## 切换与核对

先应用标准批次，再应用人员批次。人员主库中的“岗位成本”公式返回标签，单价取自同标签标准行的“12月岗位成本”。切换前的业务仍按原规则计算，从 12 月 7 日起按业务记录所属日期重算。

```shell
python manage.py import_december_cost_labels --apply <标准批次号>
python manage.py import_december_cost_labels --apply <人员批次号>
python manage.py recalculate_december_costs
```

在人员主库核对“12 月成本标签”，用“仅看待补标签”筛选七条交付线人员。授权经办人可在详情的“基本资料”补填或纠错。项目按当月实际应计业务归集，普通内部业务按一个标签取价，整日取日价，按小时取日价除以 8 再乘实际应计小时数。培训和外部结算继续适用原规则。

选取一位在两个项目发生实际业务的人员，核对修改前后的明细、金额和待补人数。例如各一整日、补为 QA 时，两项目应分别增加 406.44 元，各减少一名待补人员。职能人员有应计业务但缺价时，项目提示“取价待核对”，该人员不占待补标签名额。

## 异常与重试

- 人员单行异常可用 `--issues <批次号>` 定位来源记录和原因。修复人员关联后以相同批次号重新执行 `--apply`。后续导入保留人工纠正的标签。
- 标准缺项、重复、金额无效时继续使用上一份成功配置。修正来源后，重新预检并捕获标准批次。
- 项目待补时展示已算部分。重算失败时页面保留最近成功结果并提示失败。排除失败原因后重新执行回算命令，核对受影响项目最后成功的金额和待补人数。
