"""Reviewed old financial paths, not defaults for new catalogue entries.

Each edge names the old operation and the existing domain prerequisites. A new
field MUST be reviewed here; resource-wide expansion from FINANCE_FIELDS is not
used to select grants. Masks were not an old capability: full view is preserved,
and old read denies also deny the corresponding mask.
"""

from dataclasses import dataclass

from .finance_field_catalog import FINANCE_FIELDS, FINANCE_WORKSPACE, requires_finance_workspace

VERSION = "finance-source-paths.v3"
FIELDS = {
    "customer": """customer_code customer_name customer_full_name taxpayer_id invoice_project_name
        tax_classification_code payment_terms_days project_prefix status
        requires_quotation_signing""",
    "cash": """business_date payer summary income expense is_opening remarks status category
        object_key receivable_id finance_approval_id allocation_amount business_label project_name
        project_code acceptance_no approval_type detail_path invoice_no currency available_amount
        allocated_amount unallocated_amount selected_category_amount allocation_status balance
        balance_status source_kind reason history_actor balance_before inclusion_state
        recorded_actor
        purpose evidence_reference transaction_reference reference_scope original_entry_id
        refundable_amount repayable_amount""",
    "cash_balance": """opening_date opening_amount current_balance period_opening period_income
        period_expense period_closing readiness pending_count date_from date_to currency reason
        evidence_reference source_count source_income source_expense trend as_of_date actual_balance
        system_balance difference""",
    "bank": """bank_id bank_name name holder_name branch_name account_number currency status
        opening_date opening_amount current_balance total_balance period_opening period_income
        period_expense period_closing readiness reason evidence_reference as_of_date actual_balance
        system_balance difference original_file""",
    "cash_overview": """income expense net count coverage period category category_amount payer
        payer_amount exclusion_reason source_note""",
    "invoice": """project_name project_code invoice_no issued_on amount currency status evidence_url
        reason reversal_evidence_url invoice_file invoice_type invoice_serial_number quantity
        unit_price unit_price_source is_tax_inclusive tax_rate net_amount tax_amount confirmed_at
        confirmed_by_name received_amount outstanding_amount receipt_status due_date batch_title
        acceptance_no ocr_remark pm_name previous_pm_name mentor_pm_name parent_project_name
        project_started_on project_ended_on is_final period_start period_end approved_at
        quantity_description evidence_file acceptance_file acceptance_url material_url customer_name
        customer_full_name taxpayer_id invoice_project_name tax_classification_code
        payment_terms_days
        remarks available_amount handoff_status finance_status completed_at""",
    "receipt": """project_name amount currency status evidence_url reason reversal_evidence_url
        cash_amount source_kind reference received_on unallocated_amount batch_title invoice_no
        resolution_method resolution_receipt resolution_target_project resolution_evidence_url
        resolution_reference resolution_reason""",
    "receivable": """project_name batch_title invoice_no currency amount due_date received_amount
        outstanding_amount overdue_amount is_overdue""",
    "contract": """number application_number name contract_type scan signed_attachment
        attachment_url
        reason workstations status signing_date start_date end_date party_a party_b party_a_bank
        party_b_bank unit_price quantity amount subject terms owner creator created_at updated_at
        duration ai_result scan_attachment reviewed processing_error processing_file
        processing_status
        months monthly_average budget_category current_month_cost purchase_month purchase_amount
        is_material_purchase source_entry_url""",
    "finance_approval": """serial_number reason requested_amount approved_amount currency conclusion
        approval_type source_approval_code source_instance_code source_bound project_code
        project_name
        project_match match_reason invoice_number invoice_confirmed paid_amount unpaid_amount
        payment_difference payment_status cost_status source_status reverted payment_date
        source_line_no
        payment_amount attachments""",
    "position_cost": """position_name position_code effective_month daily_cost hourly_cost status
        source_reference is_carried change_kind change_reference restores_month deleted_at
        original_file submitted_file actor_name interval_start interval_end affected_project_count
        saved_report_count
        unsubmitted_week_count blocked_source_count""",
}
# Banking arrived after the legacy financial paths. Its fields need explicit
# grants; catalogue completeness must not silently grant them from old cash roles.
BANK_CASH_FIELDS = (
    "bank_import_batch_id",
    "bank_import_row_id",
    "bank_account_id",
    "account_label",
    "account_balance",
    "transfer_id",
    "transfer_status",
)
FIELDS["cash"] += " " + " ".join(BANK_CASH_FIELDS)
MANUAL_ONLY = {
    *(f"iam.fin_bank_{key}_view" for key in FIELDS["bank"].split()),
    *(
        f"iam.fin_bank_{key}_edit"
        for key in [
            "bank_id",
            "bank_name",
            "name",
            "holder_name",
            "branch_name",
            "account_number",
            "currency",
            "status",
            "opening_date",
            "opening_amount",
            "reason",
            "evidence_reference",
            "as_of_date",
            "actual_balance",
        ]
    ),
    "iam.fin_bank_evidence_reference_export",
    "iam.fin_bank_original_file_export",
    *(f"iam.fin_cash_{key}_view" for key in BANK_CASH_FIELDS),
    "iam.fin_cash_bank_account_id_edit",
}
FIELDS = {resource: tuple(keys.split()) for resource, keys in FIELDS.items()}


@dataclass(frozen=True)
class SourcePath:
    source: str
    resource: str
    fields: tuple[str, ...]
    action: str = "view"
    prerequisites: tuple[str, ...] = ()
    # A write's response may need reads. Denying that write must not deny reads
    # independently available from a page; its original operation still denies it.
    copy_deny: bool = True
    proof: str = ""

    @property
    def targets(self):
        return tuple(FINANCE_FIELDS[self.resource][key].code(self.action) for key in self.fields)

    @property
    def requirements(self):
        return (self.source, *self.prerequisites)


def _path(source, resource, keys, action="view", *, prerequisites=(), copy_deny=True, proof):
    return SourcePath(
        source,
        resource,
        tuple(keys.split()) if isinstance(keys, str) else tuple(keys),
        action,
        tuple(prerequisites),
        copy_deny,
        proof,
    )


INVOICE = "annotation.view_settlement_invoice"
RECEIPT = "annotation.view_settlement_receipt"
RECEIVABLE = "annotation.view_settlement_receivable"
PROJECT = "annotation.view_project"
COST = "payroll.view_position_costs"
RESOLVE = "annotation.resolve_quotation_adjustment"
LATER_INVOICE = {"received_amount", "outstanding_amount", "receipt_status"}
RESOLUTION = tuple(key for key in FIELDS["receipt"] if key.startswith("resolution_"))
ORDINARY_RECEIPT = tuple(key for key in FIELDS["receipt"] if key not in RESOLUTION)
PATHS = [
    _path(
        "annotation.view_customers", "customer", FIELDS["customer"], proof="catalog customer read"
    ),
    _path(
        "annotation.create_customer",
        "customer",
        FIELDS["customer"],
        copy_deny=False,
        proof="create-only response; no customer page added",
    ),
    _path(
        "annotation.create_customer",
        "customer",
        "customer_name customer_full_name taxpayer_id "
        "invoice_project_name tax_classification_code payment_terms_days "
        "requires_quotation_signing status",
        "edit",
        proof="catalog.save_customer create payload; non-ACTIVE still requires status operation",
    ),
    _path(
        "annotation.edit_customer",
        "customer",
        "customer_name customer_full_name taxpayer_id "
        "invoice_project_name tax_classification_code payment_terms_days "
        "requires_quotation_signing",
        "edit",
        prerequisites=("annotation.view_customers",),
        proof="catalog.save_customer patch",
    ),
    _path(
        "annotation.set_customer_status",
        "customer",
        "status",
        "edit",
        prerequisites=("annotation.view_customers",),
        proof="catalog.save_customer supplied status patch",
    ),
    _path(
        "annotation.set_customer_status",
        "customer",
        "status",
        "edit",
        prerequisites=("annotation.create_customer",),
        proof="catalog.save_customer supplied create status",
    ),
    _path(
        "annotation.view_cash_journal",
        "cash",
        tuple(key for key in FIELDS["cash"] if key not in BANK_CASH_FIELDS),
        proof="cash entry/history/candidates",
    ),
    _path(
        "annotation.view_cash_journal",
        "cash_overview",
        FIELDS["cash_overview"],
        proof="cash overview",
    ),
    _path(
        "annotation.create_cash_entry",
        "cash",
        "business_date payer summary income expense remarks purpose evidence_reference "
        "transaction_reference reference_scope reason",
        "edit",
        prerequisites=("annotation.view_cash_journal", "annotation.allocate_cash_entry"),
        proof="cash_commands.FIELDS and refund evidence; allocation gate retained",
    ),
    _path(
        "annotation.allocate_cash_entry",
        "cash",
        "receivable_id finance_approval_id allocation_amount",
        "edit",
        prerequisites=("annotation.view_cash_journal",),
        proof="cash append/create links",
    ),
    _path(
        INVOICE,
        "invoice",
        tuple(k for k in FIELDS["invoice"] if k not in LATER_INVOICE),
        prerequisites=(PROJECT,),
        proof="invoice/billing facts and candidate aliases; whole group retained",
    ),
    _path(
        RECEIVABLE,
        "invoice",
        tuple(sorted(LATER_INVOICE)),
        prerequisites=(PROJECT, INVOICE),
        proof="invoice_details._line_facts separate receivable prerequisite",
    ),
    _path(
        RECEIPT,
        "receipt",
        tuple(k for k in ORDINARY_RECEIPT if k != "cash_amount"),
        prerequisites=(PROJECT,),
        proof="settlements._receipt_out; shared cash excluded",
    ),
    _path(
        "annotation.view_cash_journal",
        "receipt",
        "cash_amount",
        prerequisites=(PROJECT, RECEIPT),
        proof="receipt cash_entry.income has separate journal permission",
    ),
    _path(
        RECEIVABLE,
        "receivable",
        FIELDS["receivable"],
        prerequisites=(PROJECT,),
        proof="settlement receivable read/cash source candidates",
    ),
    _path(
        "annotation.create_settlement_invoice",
        "invoice",
        "invoice_no issued_on amount evidence_url "
        "invoice_file invoice_type invoice_serial_number quantity unit_price "
        "is_tax_inclusive tax_rate "
        "due_date customer_full_name taxpayer_id invoice_project_name tax_classification_code",
        "edit",
        prerequisites=(PROJECT, INVOICE),
        proof="single/group invoice actual create inputs",
    ),
    _path(
        "annotation.reverse_settlement_invoice",
        "invoice",
        "reason reversal_evidence_url",
        "edit",
        prerequisites=(PROJECT, INVOICE),
        proof="invoice reversal actual inputs",
    ),
    _path(
        "annotation.create_settlement_receipt",
        "receipt",
        "amount received_on",
        "edit",
        prerequisites=(PROJECT, RECEIPT, "annotation.allocate_settlement_receipt"),
        proof="register_invoice_receipt/cash commands; disabled standalone routes remain disabled",
    ),
    _path(
        "annotation.view_contracts",
        "contract",
        FIELDS["contract"],
        proof="contract 40 slots and source URL, explicit company predicate retained",
    ),
    _path(
        "annotation.view_contracts",
        "contract",
        "application_number scan signed_attachment "
        "attachment_url scan_attachment processing_file source_entry_url",
        "export",
        proof="contract existing source links/archive _authorized_rows",
    ),
    _path(
        "integration.view_finance_approval",
        "finance_approval",
        FIELDS["finance_approval"],
        proof="canonical approval/application/payment, company/config retained",
    ),
    _path(
        "integration.view_finance_approval",
        "finance_approval",
        "attachments",
        "export",
        proof="controlled source attachment; public source-content proof additionally required",
    ),
    _path(
        COST,
        "position_cost",
        tuple(k for k in FIELDS["position_cost"] if k not in {"original_file", "submitted_file"}),
        proof="cost maintenance/history/impact; company predicate retained",
    ),
    _path(
        "payroll.view_current_position_costs",
        "position_cost",
        "position_name effective_month daily_cost hourly_cost",
        proof="four summary facts only",
    ),
    _path(
        "payroll.import_position_costs",
        "position_cost",
        "original_file submitted_file actor_name",
        prerequisites=(COST,),
        proof="import archive read requires view+import and actor/company",
    ),
    _path(
        "payroll.import_position_costs",
        "position_cost",
        "original_file submitted_file",
        "export",
        prerequisites=(COST,),
        proof="SOURCE/CONTENT file read, purpose and archive ownership retained",
    ),
    _path(
        RESOLVE,
        "invoice",
        "amount",
        prerequisites=(PROJECT, "annotation.view_quotation"),
        proof="independent quotation finance_visibility and invoice aggregate",
    ),
    _path(
        RESOLVE,
        "receipt",
        ("amount", "reference", "unallocated_amount", *RESOLUTION),
        prerequisites=(PROJECT, "annotation.view_quotation"),
        proof="old resolution context/history",
    ),
    _path(
        RESOLVE,
        "receipt",
        ("amount", *RESOLUTION),
        "edit",
        prerequisites=(PROJECT, "annotation.view_quotation"),
        proof="resolution payload; source/target receipt operations still intersect",
    ),
    _path(
        RESOLVE,
        "receipt",
        "resolution_evidence_url",
        "export",
        prerequisites=(PROJECT, "annotation.view_quotation"),
        proof="existing supplied resolution URL, never controlled target bytes",
    ),
]
for _action, _fields in (
    ("create", "position_name effective_month daily_cost"),
    ("change", "effective_month daily_cost"),
    ("delete", "effective_month"),
    ("import", "position_name effective_month daily_cost"),
):
    PATHS.append(
        _path(
            f"payroll.{_action}_position_costs",
            "position_cost",
            _fields,
            "edit",
            prerequisites=(COST,),
            proof=f"cost {_action} actual command inputs",
        )
    )
for _field in (
    "evidence_url",
    "reversal_evidence_url",
    "invoice_file",
    "evidence_file",
    "acceptance_file",
    "acceptance_url",
    "material_url",
):
    PATHS.append(
        _path(
            INVOICE,
            "invoice",
            (_field,),
            "export",
            prerequisites=(PROJECT,),
            proof="invoice/billing URL or approved-group file path; purpose checks retained",
        )
    )
for _field in ("evidence_url", "reversal_evidence_url"):
    PATHS.append(
        _path(
            RECEIPT,
            "receipt",
            (_field,),
            "export",
            prerequisites=(PROJECT,),
            proof="existing receipt/allocation evidence URL; not new controlled bytes",
        )
    )
# These operations already have independent business gates. Never infer balance
# access or correction authority from journal read access.
PATHS.append(
    _path(
        "annotation.view_cash_balance",
        "cash_balance",
        FIELDS["cash_balance"],
        proof="cash_balance._authorize and cash_reconciliations; independent balance read gate",
    )
)
for _source in ("confirm_cash_opening", "correct_cash_opening"):
    PATHS.append(
        _path(
            "annotation." + _source,
            "cash_balance",
            "opening_date opening_amount reason evidence_reference",
            "edit",
            prerequisites=("annotation.view_cash_balance",),
            proof="cash_balance opening preview/confirm with explicit opening action",
        )
    )
PATHS.append(
    _path(
        "annotation.reconcile_cash_balance",
        "cash_balance",
        "as_of_date actual_balance reason evidence_reference",
        "edit",
        prerequisites=("annotation.view_cash_balance",),
        proof="cash_adjustments.cash_reconcile_balance validated inputs",
    )
)
for _source in ("correct_cash_entry", "review_cash_history"):
    PATHS.append(
        _path(
            "annotation." + _source,
            "cash",
            "reason evidence_reference",
            "edit",
            prerequisites=("annotation.view_cash_journal",),
            proof="cash_adjustments._evidence with independent correction/review gate",
        )
    )
PATHS.append(
    _path(
        "annotation.reverse_settlement_receipt",
        "receipt",
        "reason reversal_evidence_url",
        "edit",
        prerequisites=(PROJECT, RECEIPT),
        proof="cash_adjustments._source_permissions correcting receipt evidence",
    )
)
PATHS = tuple(PATHS)

# Entry-only operations retain their own page/action gates; never infer fields.
GATE_ONLY = (
    "integration.configure_contract_sources",
    "integration.delete_contract_sources",
    "integration.sync_contracts",
    "integration.retry_contract_sync",
    "integration.view_contract_sync",
    "integration.read_finance_approval",
    "payroll.retry_position_cost_recalculation",
    "annotation.allocate_settlement_receipt",
    "annotation.reverse_settlement_receipt",
    "annotation.reverse_settlement_allocation",
)


def conversion_catalogue():
    """Return validated finite edges; new/unmapped facts stop preview, never expand."""
    errors = []
    if set(FIELDS) != set(FINANCE_FIELDS):
        errors.append("resources")
    for resource, fields in FINANCE_FIELDS.items():
        if set(FIELDS.get(resource, ())) != set(fields):
            errors.append(resource)
    edges = {source: {FINANCE_WORKSPACE} for source in GATE_ONLY}
    denies = {}
    for path in PATHS:
        targets = edges.setdefault(path.source, set())
        if requires_finance_workspace(path.resource):
            targets.add(FINANCE_WORKSPACE)
        for key in path.fields:
            field = FINANCE_FIELDS.get(path.resource, {}).get(key)
            if field is None or path.action not in field.actions:
                errors.append(f"{path.resource}.{key}.{path.action}")
                continue
            target = field.code(path.action)
            targets.add(target)
            if path.copy_deny:
                denies.setdefault(path.source, set()).add(target)
                if path.action == "view" and "mask" in field.actions:
                    denies[path.source].add(field.code("mask"))
    classified = {code for codes in edges.values() for code in codes}
    if classified & MANUAL_ONLY:
        errors.append("manual_only_granted")
    known = {
        field.code(action)
        for fields in FINANCE_FIELDS.values()
        for field in fields.values()
        for action in field.actions
    }
    errors.extend(sorted(MANUAL_ONLY - known))
    classified |= MANUAL_ONLY
    for fields in FINANCE_FIELDS.values():
        for field in fields.values():
            for action in field.actions:
                if action != "mask" and field.code(action) not in classified:
                    errors.append(field.code(action))
    return edges, denies, sorted(set(errors))
