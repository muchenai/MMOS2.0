"""Finite finance facts; aliases share a grant, new source widgets default to hidden.

This catalogue is data only. Domain services explicitly project their DTOs and
intersect existing object/company rules; it must never serialize arbitrary JSON.
"""

from dataclasses import dataclass, replace
from types import MappingProxyType

FINANCE_WORKSPACE = "iam.access_finance"
RESOURCE_LABELS = {
    "customer": "客户",
    "cash": "日记账",
    "bank": "银行账户",
    "cash_overview": "财务概览",
    "cash_balance": "公司总余额",
    "invoice": "发票及开票事项",
    "receipt": "回款",
    "receivable": "应收",
    "contract": "合同",
    "finance_approval": "财务审批",
    "position_cost": "岗位成本",
}
ACTION_LABELS = {"view": "完整查看", "mask": "脱敏查看", "edit": "修改", "export": "原件访问"}


@dataclass(frozen=True)
class FinanceField:
    resource: str
    key: str
    name: str
    group: str
    actions: tuple[str, ...] = ("view",)
    mask: str | None = None
    dependencies: tuple[str, ...] = ()
    # Direct full-view grants, not recursively evaluated disclosure decisions.
    full_grant_dependencies: tuple[str, ...] = ()
    original_dependencies: tuple[str, ...] = ()

    def code(self, action="view"):
        return finance_field_code(self.resource, self.key, action)


def finance_field_code(resource, field, action="view"):
    return f"iam.fin_{resource}_{field}_{action}"


def _fields(resource, rows):
    """Compact, explicit static rows: key | label | flags (e=edit, m=mask, x=original)."""
    result = {}
    for line in rows.strip().splitlines():
        key, name, flags = line.strip().split("|")
        actions = ("view",) + tuple(
            a for flag, a in (("m", "mask"), ("e", "edit"), ("x", "export")) if flag in flags
        )
        result[key] = FinanceField(
            resource,
            key,
            name,
            "原件" if "x" in flags else "字段",
            actions,
            "last4" if "m" in flags else None,
        )
    return result


# Technical IDs, versions, pagination and capability booleans are not facts.
# Their precise allowlist belongs to the owning DTO projection, never a wildcard.
_FIELDS = {
    "customer": _fields(
        "customer",
        """
customer_code|客户编号|
customer_name|客户简称|e
customer_full_name|客户全称|e
taxpayer_id|纳税人识别号|em
invoice_project_name|开票项目名称|e
tax_classification_code|税收分类编码|e
payment_terms_days|账期天数|e
project_prefix|项目编号前缀|
status|客户状态|e
requires_quotation_signing|需要报价签单|e
""",
    ),
    "bank": _fields(
        "bank",
        """
bank_id|银行标识|e
bank_name|银行名称|e
name|账户名称|e
holder_name|开户名称|e
branch_name|开户支行|e
account_number|银行账号|em
currency|账户币种|e
status|账户状态|e
opening_date|账户期初日期|e
opening_amount|账户期初金额|e
current_balance|账户余额|
total_balance|账户总余额|
period_opening|期间期初|
period_income|期间收入|
period_expense|期间支出|
period_closing|期间期末|
readiness|核对状态|
reason|操作原因|e
evidence_reference|银行依据|ex
as_of_date|核对日期|e
actual_balance|实有余额|e
system_balance|账面余额|
difference|余额差异|
original_file|银行原件|x
""",
    ),
    "cash": _fields(
        "cash",
        """
bank_import_batch_id|银行导入批次|
bank_import_row_id|银行原始行|
bank_account_id|资金账户|e
account_label|资金账户名称|
account_balance|账户余额|
transfer_id|内部转账标识|
transfer_status|内部转账状态|
business_date|业务日期|e
payer|收付款人|e
summary|摘要|e
income|收入|e
expense|支出|e
is_opening|期初记录|
remarks|备注|e
status|流水状态|
category|关联类别|
object_key|关联对象|
receivable_id|关联应收|e
finance_approval_id|关联财务审批|e
allocation_amount|关联金额|e
business_label|关联业务名称|
project_name|关联项目名称|
project_code|关联项目编号|
acceptance_no|关联验收编号|
approval_type|关联审批类型|
detail_path|关联详情链接|
invoice_no|关联发票号码|
currency|币种|
available_amount|可关联金额|
allocated_amount|已关联金额|
unallocated_amount|未关联金额|
selected_category_amount|选定类别金额|
allocation_status|关联状态|
balance|余额|
balance_status|余额状态|
balance_before|发生前余额|
inclusion_state|资金计入状态|
recorded_actor|登记人|
purpose|资金用途|e
evidence_reference|资金依据|e
transaction_reference|交易参考号|e
reference_scope|交易来源范围|e
original_entry_id|原资金流水|
refundable_amount|可退金额|
repayable_amount|可归还金额|
source_kind|流水来源|
reason|历史操作原因|e
history_actor|历史操作人|
""",
    ),
    "cash_balance": _fields(
        "cash_balance",
        """
opening_date|开账日期|e
opening_amount|期初金额|e
current_balance|当前余额|
period_opening|期间期初|
period_income|期间流入|
period_expense|期间流出|
period_closing|期间期末|
readiness|余额状态|
pending_count|待核对数|
date_from|期间开始|
date_to|期间结束|
currency|币种|
reason|操作原因|e
evidence_reference|依据|e
source_count|来源数量|
source_income|来源收入|
source_expense|来源支出|
trend|日末余额趋势|
as_of_date|核对日期|e
actual_balance|实际汇总余额|e
system_balance|核对系统余额|
difference|核对差额|
""",
    ),
    "cash_overview": _fields(
        "cash_overview",
        """
income|收入合计|
expense|支出合计|
net|净额|
count|有效流水数|
coverage|统计覆盖范围|
period|统计期间|
category|构成类别|
category_amount|类别金额|
payer|收付款人|
payer_amount|收付款人金额|
exclusion_reason|排除原因|
source_note|数据来源说明|
""",
    ),
    "invoice": _fields(
        "invoice",
        """
project_name|项目名称|
project_code|项目编号|
invoice_no|发票号码|e
issued_on|开票日期|e
amount|发票及分配金额|e
currency|币种|
status|发票及开票状态|
evidence_url|证据链接|ex
reason|更正原因|e
reversal_evidence_url|更正证据链接|ex
invoice_file|发票原件|ex
invoice_type|发票类型|e
invoice_serial_number|发票流水号|e
quantity|数量|e
unit_price|单价|e
unit_price_source|单价来源|
is_tax_inclusive|含税标志|e
tax_rate|税率|e
net_amount|不含税金额|
tax_amount|税额|
confirmed_at|确认时间|
confirmed_by_name|确认人|
received_amount|已收金额|
outstanding_amount|未收金额|
receipt_status|收款状态|
due_date|到期日|e
batch_title|验收批次名称|
acceptance_no|验收编号|
ocr_remark|识别备注|
pm_name|项目经理|
previous_pm_name|前项目经理|
mentor_pm_name|指导项目经理|
parent_project_name|父项目名称|
project_started_on|项目开始日期|
project_ended_on|项目结束日期|
is_final|是否最终验收|
period_start|验收开始日期|
period_end|验收结束日期|
approved_at|验收批准时间|
quantity_description|数量说明|
evidence_file|验收证据原件|x
acceptance_file|验收原件|x
acceptance_url|验收链接|x
material_url|材料链接|x
customer_name|客户简称|
customer_full_name|客户全称|e
taxpayer_id|纳税人识别号|em
invoice_project_name|开票项目名称|e
tax_classification_code|税收分类编码|e
payment_terms_days|账期天数|
remarks|验收备注|
available_amount|可开票金额|
handoff_status|交接状态|
finance_status|财务办理状态|
completed_at|办结时间|
""",
    ),
    "receipt": _fields(
        "receipt",
        """
project_name|项目名称|
amount|回款及分配金额|e
currency|币种|
status|回款状态|
evidence_url|回款证据链接|x
reason|更正原因|e
reversal_evidence_url|更正证据链接|ex
cash_amount|流水金额|
source_kind|回款来源|
reference|回款凭据号|
received_on|回款日期|e
unallocated_amount|未分配金额|
batch_title|验收批次名称|
invoice_no|发票号码|
resolution_method|差额处理方式|e
resolution_receipt|差额来源收款|e
resolution_target_project|差额转入项目|e
resolution_evidence_url|差额处理证据链接|ex
resolution_reference|差额处理凭据号|e
resolution_reason|差额处理说明|e
""",
    ),
    "receivable": _fields(
        "receivable",
        """
project_name|项目名称|
batch_title|验收批次名称|
invoice_no|发票号码|
currency|币种|
amount|应收金额|
due_date|到期日|
received_amount|已收金额|
outstanding_amount|未收金额|
overdue_amount|逾期金额|
is_overdue|是否逾期|
""",
    ),
    "finance_approval": _fields(
        "finance_approval",
        """
serial_number|审批编号|
reason|申请事由|
requested_amount|申请金额|
approved_amount|批准金额|
currency|币种|
conclusion|审批结论|
approval_type|审批类型|
source_approval_code|源审批定义编号|
source_instance_code|源审批实例编号|
source_bound|来源绑定状态|
project_code|项目编号|
project_name|项目名称|
project_match|项目匹配状态|
match_reason|项目匹配原因|
invoice_number|发票号码|
invoice_confirmed|发票确认状态|
paid_amount|实付金额|
unpaid_amount|未付金额|
payment_difference|付款差额|
payment_status|付款状态|
cost_status|成本状态|
source_status|源审批状态|
reverted|是否撤销|
payment_date|付款日期|
source_line_no|付款明细行号|
payment_amount|付款明细金额|
attachments|审批原件|x
""",
    ),
    "position_cost": _fields(
        "position_cost",
        """
position_name|岗位名称|e
position_code|岗位编号|
effective_month|生效月份|e
daily_cost|日成本|e
hourly_cost|小时成本|
status|成本状态|
source_reference|来源标识|
is_carried|是否沿用|
change_kind|变更类型|
change_reference|变更来源|
restores_month|恢复月份|
deleted_at|删除时间|
original_file|导入原件|x
submitted_file|导入提交文件|x
actor_name|导入操作人|
interval_start|影响开始月份|
interval_end|影响结束月份|
affected_project_count|受影响项目数|
saved_report_count|已保存报表数|
unsubmitted_week_count|未提交周报数|
blocked_source_count|阻塞来源数|
""",
    ),
}

# Explicit mapping of the 40 source slots (including unavailable source slots).
# No cross-module import of integration's internal parser or guessed source IDs.
CONTRACT_FIELD_KEYS = MappingProxyType(
    {
        "合同编号": "number",
        "申请编号": "application_number",
        "合同名称": "name",
        "合同类型": "contract_type",
        "合同扫描件": "scan",
        "双签合同附件": "signed_attachment",
        "合同附件（超链接）": "attachment_url",
        "申请事由": "reason",
        "工位数": "workstations",
        "合同状态": "status",
        "签订日期": "signing_date",
        "合同开始日期": "start_date",
        "合同到期日期": "end_date",
        "甲方名称": "party_a",
        "乙方名称": "party_b",
        "甲方银行账户信息": "party_a_bank",
        "乙方银行账户信息（含账号、开户行、名称）": "party_b_bank",
        "单价": "unit_price",
        "数量（面积/台数等）": "quantity",
        "合同总金额": "amount",
        "标的物（项目/用途/地点）": "subject",
        "合同主要条款（付款周期/单价/计价方式/付款周期及方式等）": "terms",
        "负责人": "owner",
        "创建人": "creator",
        "创建时间": "created_at",
        "最后更新时间": "updated_at",
        "合同期": "duration",
        "AI提取结果": "ai_result",
        "合同扫描件附件": "scan_attachment",
        "人工已复核": "reviewed",
        "智能文档处理错误": "processing_error",
        "智能文档处理文件ID": "processing_file",
        "智能文档处理状态": "processing_status",
        "合同月数": "months",
        "月均费用": "monthly_average",
        "预算科目": "budget_category",
        "本月费用": "current_month_cost",
        "采购发生月份": "purchase_month",
        "采购发生金额": "purchase_amount",
        "是否物资采购": "is_material_purchase",
    }
)
_CONTRACT_ORIGINALS = {
    "application_number",
    "scan",
    "signed_attachment",
    "attachment_url",
    "scan_attachment",
    "processing_file",
    "source_entry_url",
}
_FIELDS["contract"] = {
    key: FinanceField(
        "contract",
        key,
        name,
        "原件" if key in _CONTRACT_ORIGINALS else "字段",
        ("view", "export") if key in _CONTRACT_ORIGINALS else ("view",),
    )
    for name, key in CONTRACT_FIELD_KEYS.items()
}
_FIELDS["contract"]["source_entry_url"] = FinanceField(
    "contract", "source_entry_url", "来源记录链接", "原件", ("view", "export")
)
for _key in ("party_a_bank", "party_b_bank"):
    _FIELDS["contract"][_key] = replace(
        _FIELDS["contract"][_key], actions=("view", "mask"), mask="redacted"
    )


def _depend(resource, field, *dependencies):
    _FIELDS[resource][field] = replace(_FIELDS[resource][field], dependencies=tuple(dependencies))


# Derived values and unstructured content must not reveal a hidden input.

_depend("bank", "current_balance", "opening_date", "opening_amount")
_depend("bank", "total_balance", "current_balance")
_depend("bank", "system_balance", "current_balance")
_depend("bank", "difference", "actual_balance", "system_balance")
for _key in ("period_opening", "period_closing"):
    _depend("bank", _key, "current_balance")
_depend("cash_balance", "system_balance", "current_balance")
_depend("cash_balance", "difference", "actual_balance", "system_balance")
_depend("cash", "refundable_amount", "income", "expense")
_depend("cash", "repayable_amount", "income", "expense")

_depend("cash_balance", "current_balance", "opening_date", "opening_amount")
for _key in ("period_opening", "period_closing"):
    _depend("cash_balance", _key, "current_balance")
_depend("cash_balance", "trend", "current_balance", "date_from", "date_to")
_depend("cash_overview", "net", "income", "expense")
for _key in ("category_amount", "payer_amount", "exclusion_reason", "source_note"):
    _depend("cash_overview", _key, "income", "expense")
for _key in (
    "summary",
    "remarks",
    "reason",
    "balance",
    "balance_status",
    "unallocated_amount",
    "allocation_status",
):
    _depend("cash", _key, "income", "expense", "allocation_amount")
_depend("cash", "balance", "income", "expense", "allocation_amount", "business_date")
_depend("cash", "recorded_actor", "history_actor")
_depend("cash", "balance_before", "balance")
for _key in ("allocated_amount", "selected_category_amount"):
    _depend("cash", _key, "allocation_amount")
for _key in ("unit_price", "unit_price_source", "net_amount", "tax_amount"):
    _depend("invoice", _key, "amount", "quantity", "tax_rate", "is_tax_inclusive")
for _key in ("outstanding_amount", "receipt_status"):
    _depend("invoice", _key, "amount", "received_amount")
for _key in ("reason", "ocr_remark", "quantity_description", "remarks", "finance_status"):
    _depend("invoice", _key, "amount")
# Candidate available_amount is a literal copy of the current billing target.
_depend("invoice", "available_amount", "amount")
_depend("receipt", "unallocated_amount", "amount")
_depend("receipt", "reason", "amount")
_depend("receipt", "resolution_reason", "amount")
_depend("receipt", "resolution_evidence_url", "amount", "resolution_reference", "resolution_reason")
_depend("receivable", "outstanding_amount", "amount", "received_amount")
_depend("receivable", "overdue_amount", "outstanding_amount", "due_date")
_depend("receivable", "is_overdue", "overdue_amount")
for _key in ("unpaid_amount", "payment_difference", "payment_status"):
    _depend("finance_approval", _key, "approved_amount", "paid_amount")
_depend("finance_approval", "reason", "requested_amount", "approved_amount", "payment_amount")
_depend("position_cost", "hourly_cost", "daily_cost")
for _key in ("source_reference", "change_reference"):
    _depend("position_cost", _key, "daily_cost")

# Opaque source text may contain *any* contract fact, including another opaque
# slot. Require every direct full-view grant without recursively asking whether
# those other opaque slots may be disclosed (which would introduce cycles).
_CONTRACT_OPAQUE = _CONTRACT_ORIGINALS | {
    "reason",
    "subject",
    "terms",
    "ai_result",
    "processing_error",
    "party_a_bank",
    "party_b_bank",
}
for _key in _CONTRACT_OPAQUE:
    _FIELDS["contract"][_key] = replace(
        _FIELDS["contract"][_key],
        full_grant_dependencies=tuple(k for k in _FIELDS["contract"] if k != _key),
    )
_depend("contract", "monthly_average", "amount", "months")
_depend("contract", "current_month_cost", "amount", "months")
_depend("contract", "unit_price", "amount", "quantity")

# Declared original content boundaries; not arbitrary-upload classification.
INVOICE_ORIGINAL_CONTENT_FIELDS = (
    "project_name",
    "project_code",
    "invoice_no",
    "issued_on",
    "amount",
    "currency",
    "status",
    "evidence_url",
    "reason",
    "reversal_evidence_url",
    "invoice_file",
    "invoice_type",
    "invoice_serial_number",
    "quantity",
    "unit_price",
    "unit_price_source",
    "is_tax_inclusive",
    "tax_rate",
    "net_amount",
    "tax_amount",
    "confirmed_at",
    "confirmed_by_name",
    "due_date",
    "batch_title",
    "acceptance_no",
    "ocr_remark",
    "pm_name",
    "previous_pm_name",
    "mentor_pm_name",
    "parent_project_name",
    "project_started_on",
    "project_ended_on",
    "is_final",
    "period_start",
    "period_end",
    "approved_at",
    "quantity_description",
    "evidence_file",
    "acceptance_file",
    "acceptance_url",
    "material_url",
    "customer_name",
    "customer_full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
    "payment_terms_days",
    "remarks",
    "available_amount",
    "handoff_status",
    "finance_status",
    "completed_at",
)
RESOLUTION_ORIGINAL_CONTENT_FIELDS = (
    "amount",
    "resolution_method",
    "resolution_receipt",
    "resolution_target_project",
    "resolution_evidence_url",
    "resolution_reference",
    "resolution_reason",
)

# An original cannot be field-redacted. Every possible canonical fact needs a
# complete read grant; unknown approval widgets are excluded by domain projection,
# and their presence must additionally block raw source attachment access.
for _resource, _items in _FIELDS.items():
    for _key, _field in tuple(_items.items()):
        if "export" in _field.actions:
            # Ordinary receipt evidence is not a quotation-resolution original.
            # Resolution copies separately require their own fields in the domain.
            content = (
                INVOICE_ORIGINAL_CONTENT_FIELDS
                if (_resource, _key) == ("invoice", "invoice_file")
                else RESOLUTION_ORIGINAL_CONTENT_FIELDS
                if (_resource, _key) == ("receipt", "resolution_evidence_url")
                else tuple(
                    k
                    for k in _items
                    if not (_resource == "receipt" and k.startswith("resolution_"))
                )
            )
            _items[_key] = replace(
                _field, original_dependencies=tuple(k for k in content if k != _key)
            )

FINANCE_FIELDS = MappingProxyType({r: MappingProxyType(items) for r, items in _FIELDS.items()})
FINANCE_PERMISSION_FIELDS = MappingProxyType(
    {
        field.code(action): (field, action)
        for items in FINANCE_FIELDS.values()
        for field in items.values()
        for action in field.actions
    }
)
FINANCE_PERMISSION_CODES = frozenset((FINANCE_WORKSPACE, *FINANCE_PERMISSION_FIELDS))
FINANCE_MODEL_PERMISSIONS = (("access_finance", "访问财务模块"),) + tuple(
    (
        code.removeprefix("iam."),
        f"{RESOURCE_LABELS[field.resource]} · {field.name} · {ACTION_LABELS[action]}",
    )
    for code, (field, action) in FINANCE_PERMISSION_FIELDS.items()
)


def requires_finance_workspace(resource: str) -> bool:
    return resource != "customer"


def finance_permission_dependencies(code):
    field_action = FINANCE_PERMISSION_FIELDS.get(code)
    if not field_action:
        return ()
    field, action = field_action
    dependencies = [FINANCE_WORKSPACE] if requires_finance_workspace(field.resource) else []
    if action in {"edit", "export"}:
        dependencies.append(field.code())
    dependencies.extend(finance_field_code(field.resource, key) for key in field.dependencies)
    if action != "mask":
        dependencies.extend(
            finance_field_code(field.resource, key) for key in field.full_grant_dependencies
        )
    if action == "export":
        dependencies.extend(
            finance_field_code(field.resource, key) for key in field.original_dependencies
        )
    return tuple(dict.fromkeys(dependencies))


def mask_finance_value(resource, field, value):
    """Return only approved masked text; never stringify containers or amounts."""
    definition = FINANCE_FIELDS.get(resource, {}).get(field)
    if not definition or not definition.mask or not isinstance(value, str):
        return None
    if not value:
        return ""
    if definition.mask == "redacted":
        return "***"
    return "*" * len(value) if len(value) <= 4 else "*" * (len(value) - 4) + value[-4:]
