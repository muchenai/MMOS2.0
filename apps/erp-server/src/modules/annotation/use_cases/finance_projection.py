"""Explicit financial DTO projections; never serialize unknown source keys.

One call context serves all rows. Project reads use a separate finite projection
and cannot be selected by a client-provided policy flag.
"""

from functools import wraps

from modules.iam.services import (
    finance_authorization,
    finance_field_access,
    finance_workspace_allowed,
    mask_finance_value,
    require_finance_fields,
    require_finance_resource,
    require_finance_workspace,
)

from ..company_snapshots import basic_company_display

CUSTOMER_FIELDS = [
    "customer_code",
    "customer_name",
    "customer_full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
    "payment_terms_days",
    "project_prefix",
    "status",
    "requires_quotation_signing",
]
CASH_FIELDS = [
    "bank_import_batch_id",
    "bank_import_row_id",
    "bank_account_id",
    "account_label",
    "account_balance",
    "transfer_id",
    "transfer_status",
    "purpose",
    "evidence_reference",
    "transaction_reference",
    "reference_scope",
    "original_entry_id",
    "refundable_amount",
    "repayable_amount",
    "business_date",
    "payer",
    "summary",
    "income",
    "expense",
    "is_opening",
    "remarks",
    "status",
    "category",
    "object_key",
    "receivable_id",
    "finance_approval_id",
    "allocation_amount",
    "business_label",
    "project_name",
    "project_code",
    "acceptance_no",
    "approval_type",
    "detail_path",
    "invoice_no",
    "currency",
    "available_amount",
    "allocated_amount",
    "unallocated_amount",
    "selected_category_amount",
    "allocation_status",
    "balance",
    "balance_status",
    "balance_before",
    "inclusion_state",
    "recorded_actor",
    "source_kind",
    "reason",
    "history_actor",
]
INVOICE_FIELDS = [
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
    "received_amount",
    "outstanding_amount",
    "receipt_status",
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
]
RECEIPT_FIELDS = [
    "project_name",
    "amount",
    "currency",
    "status",
    "evidence_url",
    "reason",
    "reversal_evidence_url",
    "cash_amount",
    "source_kind",
    "reference",
    "received_on",
    "unallocated_amount",
    "batch_title",
    "invoice_no",
]
RECEIVABLE_FIELDS = [
    "project_name",
    "batch_title",
    "invoice_no",
    "currency",
    "amount",
    "due_date",
    "received_amount",
    "outstanding_amount",
    "overdue_amount",
    "is_overdue",
]
OVERVIEW_FIELDS = [
    "income",
    "expense",
    "net",
    "count",
    "coverage",
    "period",
    "category",
    "payer",
    "source_note",
]
MAPS = {
    "cash_balance": {
        key: key
        for key in [
            "as_of_date",
            "actual_balance",
            "system_balance",
            "difference",
            "opening_date",
            "opening_amount",
            "current_balance",
            "period_opening",
            "period_income",
            "period_expense",
            "period_closing",
            "readiness",
            "pending_count",
            "date_from",
            "date_to",
            "currency",
            "reason",
            "evidence_reference",
            "source_count",
            "source_income",
            "source_expense",
        ]
    },
    "customer": {key: key for key in CUSTOMER_FIELDS},
    "cash": {key: key for key in CASH_FIELDS}
    | {
        "bank_import_batch_id": "source_kind",
        "bank_import_row_id": "source_kind",
        "amount": "allocation_amount",
        "label": "business_label",
        "actor_id": "history_actor",
        "recorded_actor_name": "recorded_actor",
    },
    "invoice": {key: key for key in INVOICE_FIELDS}
    | {
        "company_confirmed_at": "confirmed_at",
        "company_confirmed_by_id": "confirmed_by_name",
        "company_confirmed_by_name": "confirmed_by_name",
        "invoice_file_id": "invoice_file",
        "invoice_file_name": "invoice_file",
        "evidence_file_id": "evidence_file",
        "acceptance_file_id": "acceptance_file",
        "total_amount": "amount",
        "current_target_amount": "amount",
        "target_amount": "amount",
        "closed_reason": "reason",
        "current_target_total_amount": "amount",
        "invoice_status": "status",
        "title": "batch_title",
        "sequence": "batch_title",
    },
    "receipt": {key: key for key in RECEIPT_FIELDS},
    "receivable": {key: key for key in RECEIVABLE_FIELDS},
    "cash_overview": {key: key for key in OVERVIEW_FIELDS},
}
# IDs intentionally exclude file references and business associations controlled by fields.
TECHNICAL = frozenset(
    [
        "id",
        "customer_id",
        "version",
        "project_id",
        "group_id",
        "billing_application_id",
        "submitted_at",
        "company_confirmed",
        "needs_reconfirmation",
        "reconfirmation_reason",
        "batch_id",
        "invoice_id",
        "receipt_id",
        "receivable_id",
        "cash_entry_id",
        "source_event_id",
        "billing_request_id",
        "approval_group_id",
        "approved_by_id",
        "actor_id",
        "created_at",
        "updated_at",
        "action",
        "kind",
        "member_count",
        "attempts",
        "error_code",
        "sync_status",
        "sync_error",
        "sync_pending",
        "can_view_receipts",
        "replacement_entry_id",
        "can_manage_transfer",
        "can_correct",
        "can_refund",
        "can_repay",
        "can_review_history",
    ]
)
ORIGINAL_FIELDS = frozenset(
    [
        "evidence_url",
        "reversal_evidence_url",
        "invoice_file",
        "evidence_file",
        "acceptance_file",
        "acceptance_url",
        "material_url",
    ]
)
CHILDREN = frozenset(("allocations", "members", "invoice_facts"))
PROJECT_FIELDS = frozenset(
    [
        "project_name",
        "project_code",
        "customer_name",
        "invoice_no",
        "issued_on",
        "amount",
        "currency",
        "status",
        "received_amount",
        "outstanding_amount",
        "receipt_status",
        "due_date",
        "batch_title",
        "acceptance_no",
        "is_final",
        "period_start",
        "period_end",
        "approved_at",
        "source_kind",
        "reference",
        "received_on",
        "unallocated_amount",
        "overdue_amount",
        "is_overdue",
        "total_amount",
        "current_target_amount",
        "current_target_total_amount",
        "invoice_status",
        "handoff_status",
        "finance_status",
        "completed_at",
    ]
)


def _walk_rows(value):
    if not isinstance(value, dict):
        return
    yield value
    for key in ("items", "allocations", "members", "invoice_facts"):
        children = value.get(key)
        if isinstance(children, dict):
            yield from _walk_rows(children)
        elif isinstance(children, list):
            for child in children:
                yield from _walk_rows(child)


def _cash_alias_access(row, access):
    """Stored link strings repeat the typed association, including old snapshots."""
    object_key = row.get("object_key")
    prefix = object_key.split("/", 1)[0] if isinstance(object_key, str) else None
    associations = []
    if row.get("receivable_id") is not None or prefix == "receivable":
        associations.append("receivable_id")
    if row.get("finance_approval_id") is not None or prefix == "finance-approval":
        associations.append("finance_approval_id")
    dependencies = {"object_key": associations, "detail_path": associations}
    if "finance_approval_id" in associations:
        dependencies["category"] = ["approval_type"]
    result = dict(access)
    for field, required in dependencies.items():
        if any(access[key]["read"] != "full" for key in required):
            result[field] = {"read": "hidden", "editable": False, "exportable": False}
    return result


class FinanceProjection:
    def __init__(self, actor, *, context=None, value=None):
        self.actor = actor
        self.context = context or require_finance_workspace(actor)
        self.project_owners = {}
        self.batch_projects = {}
        self.application_owners = {}
        self._access = {}
        if value is not None:
            self.load(value)

    def load(self, value):
        from ..models import AcceptanceBatch, BillingApplicationMember, Project

        rows = list(_walk_rows(value))
        application_ids = {
            row["billing_application_id"] for row in rows if row.get("billing_application_id")
        }
        for application_id, owner_id in BillingApplicationMember.objects.filter(
            application_id__in=application_ids
        ).values_list("application_id", "batch__project__pm_id"):
            self.application_owners.setdefault(application_id, set()).add(owner_id)
        batch_ids = {row["batch_id"] for row in rows if row.get("batch_id")}
        for batch_id, project_id, owner_id in AcceptanceBatch.objects.filter(
            pk__in=batch_ids
        ).values_list("pk", "project_id", "project__pm_id"):
            self.batch_projects[batch_id] = project_id
            self.project_owners[project_id] = owner_id
        projects = {row["project_id"] for row in rows if row.get("project_id")} - set(
            self.project_owners
        )
        self.project_owners.update(
            Project.objects.filter(pk__in=projects).values_list("pk", "pm_id")
        )

    def owners(self, row, inherited=()):
        project_id = self.batch_projects.get(row.get("batch_id")) or row.get("project_id")
        owners = {self.project_owners.get(project_id)} if project_id else set()
        owners.update(self.application_owners.get(row.get("billing_application_id"), ()))
        # Group work items carry their first project's id in the envelope. The
        # total still belongs to every member, not just that navigation anchor.
        for key in CHILDREN:
            children = row.get(key) or []
            if isinstance(children, dict):
                children = [children]
            for child in children:
                owners.update(self.owners(child, tuple(owners) or inherited))
        return tuple(owners) or inherited or (None,)

    def access(self, resource, owners=(None,)):
        key = (resource, tuple(sorted(set(owners), key=lambda item: item or 0)))
        if key not in self._access:
            maps = [
                finance_field_access(
                    self.actor, resource, owner_person_id=owner, context=self.context
                )
                for owner in key[1]
            ]
            access = {}
            for field in maps[0]:
                values = [item[field] for item in maps]
                access[field] = {
                    "read": "hidden"
                    if any(item["read"] == "hidden" for item in values)
                    else "masked"
                    if any(item["read"] == "masked" for item in values)
                    else "full",
                    "editable": all(item["editable"] for item in values),
                    "exportable": all(item["exportable"] for item in values),
                }
            if resource == "cash":
                bank_access = self.access("bank")
                access = dict(access)
                for key_name, dependencies in {
                    "bank_account_id": ("bank_id", "name"),
                    "account_label": ("name",),
                    "account_balance": ("current_balance", "opening_amount", "opening_date"),
                    "transfer_id": ("name",),
                    "transfer_status": ("name",),
                }.items():
                    if not all(bank_access[d]["read"] == "full" for d in dependencies):
                        access[key_name] = {
                            "read": "hidden",
                            "editable": False,
                            "exportable": False,
                        }
                from .operations.cash_balance import balance_capabilities

                balance_access = self.access("cash_balance")
                if not hasattr(self, "_balance_allowed"):
                    self._balance_allowed = balance_capabilities(self.actor, context=self.context)[
                        "can_view_balance"
                    ] and all(
                        balance_access[k]["read"] == "full"
                        for k in ("opening_date", "opening_amount", "current_balance")
                    )
                if not self._balance_allowed:
                    access = dict(access)
                    for balance_key in ("balance", "balance_before", "balance_status"):
                        access[balance_key] = {
                            "read": "hidden",
                            "editable": False,
                            "exportable": False,
                        }
            self._access[key] = access
        return self._access[key]

    def row(self, resource, row, *, inherited=(), aliases=None):
        owners = self.owners(row, inherited)
        access = self.access(resource, owners)
        if resource == "cash":
            access = _cash_alias_access(row, access)
        mapping = MAPS[resource] | (aliases or {})
        if resource == "cash":
            mapping = mapping | {"legacy_funds_kind": "bank_account_id"}
        technical = TECHNICAL - {
            "project_id",
            "customer_id",
            "batch_id",
            "invoice_id",
            "cash_entry_id",
            "receivable_id",
            "source_event_id",
            "approved_by_id",
            "actor_id",
            "group_id",
            "approval_group_id",
            "billing_application_id",
        }
        output = {key: row[key] for key in technical if key in row}
        if resource == "invoice":
            if "company_current_status" in row:
                output["company_current_status"] = row["company_current_status"]
            if "company_id" in row:
                output["company_id"] = row["company_id"]
            if "company_snapshot" in row:
                output["company_snapshot"] = basic_company_display(row["company_snapshot"])
        if resource == "customer" and "customer_id" in row:
            output["customer_id"] = row["customer_id"]
        id_fields = {
            "project_id": "project_name",
            "customer_id": "customer_name",
            "batch_id": "batch_title",
            "acceptance_id": "acceptance_no",
            "invoice_id": "invoice_no",
            "cash_entry_id": "cash_amount",
            "receivable_id": "invoice_no",
        }
        for key, canonical in id_fields.items():
            if (
                key in row
                and not (resource == "customer" and key == "customer_id")
                and not (resource == "cash" and key == "receivable_id")
            ):
                # Billing members identify batches by acceptance number, not a title.
                readable = access.get(canonical, {}).get("read") == "full"
                if key == "batch_id" and resource == "invoice" and "batch_title" not in row:
                    readable = access["acceptance_no"]["read"] == "full"
                output[key] = row[key] if readable else None
        for key in ("group_id", "approval_group_id", "billing_application_id"):
            if key in row:
                output[key] = (
                    row[key]
                    if all(
                        access.get(field, {}).get("read") == "full"
                        for field in ("project_name", "project_code")
                    )
                    else None
                )
        for key, canonical in mapping.items():
            if key not in row:
                continue
            decision = access.get(canonical, {})
            value = row[key]
            if canonical in ORIGINAL_FIELDS and not decision.get("exportable"):
                value = None
            elif decision.get("read") == "masked":
                value = mask_finance_value(resource, canonical, value)
            elif decision.get("read") != "full":
                value = None
            if (
                resource == "invoice"
                and key == "invoice_status"
                and access["amount"]["read"] != "full"
            ):
                value = None
            if (
                resource == "invoice"
                and key == "project_name"
                and (row.get("group_id") or row.get("billing_application_id"))
                and access["customer_name"]["read"] != "full"
            ):
                value = None
            output[key] = value
        output["field_access"] = access
        for key in CHILDREN:
            if key in row:
                value = row[key]
                output[key] = (
                    self.row(resource, value, inherited=owners)
                    if isinstance(value, dict)
                    else [self.row(resource, child, inherited=owners) for child in value]
                    if value is not None
                    else None
                )
        if resource == "cash":
            if "business" in row:
                output["business"] = (
                    self.row(resource, row["business"]) if row["business"] else None
                )
                if output["business"] and access["detail_path"]["read"] != "full":
                    output["business"]["detail_path"] = None
                    output["business"]["field_access"] = {
                        **output["business"]["field_access"],
                        "detail_path": access["detail_path"],
                    }
            if "history" in row:
                output["history"] = [
                    self.row(resource, revision)
                    | {"snapshot": self.row(resource, revision["snapshot"])}
                    for revision in row["history"]
                ]
        if "history" in row and resource == "invoice":
            output["history"] = [
                {key: event[key] for key in ("id", "error_code", "attempted_at") if key in event}
                | {
                    "field_access": {"handoff_status": access["handoff_status"]},
                    "status": event.get("status")
                    if access["handoff_status"]["read"] == "full"
                    else None,
                }
                for event in row["history"]
            ]
        if "application_history" in row and resource == "invoice":
            output["application_history"] = [
                {
                    "id": event["id"],
                    "created_at": event["created_at"],
                    "field_access": access,
                    "action": event["action"] if access["status"]["read"] == "full" else None,
                    "reason": event.get("reason", "")
                    if access["reason"]["read"] == "full"
                    else None,
                    "actor_id": None,
                }
                for event in row["application_history"]
            ]
        for key in (
            "can_cancel",
            "can_return",
            "can_reverse",
            "can_allocate",
            "can_record_receipt",
            "can_create_invoice",
            "can_confirm_company",
            "can_complete_zero",
            "can_retry",
        ):
            if key in row:
                # Field permissions can only further restrict a domain action.
                # A denied domain action needs no secondary field lookups.
                if not row[key]:
                    output[key] = False
                    continue
                required = {
                    "can_cancel": ("reason",),
                    "can_return": ("reason",),
                    "can_reverse": ("reason", "reversal_evidence_url"),
                    "can_create_invoice": ("invoice_no", "issued_on", "amount", "invoice_file"),
                    "can_confirm_company": (),
                    "can_complete_zero": ("reason",),
                    "can_record_receipt": (),
                    "can_allocate": ("amount",),
                    "can_retry": (),
                }[key]
                if key == "can_create_invoice" and "application_history" in row:
                    required = ("invoice_no", "issued_on", "invoice_file")
                allowed = all(access.get(field, {}).get("editable") for field in required)
                if key == "can_create_invoice" and "application_history" in row:
                    allowed = allowed and access["amount"]["read"] == "full"
                if key == "can_complete_zero":
                    allowed = allowed and access.get("amount", {}).get("read") == "full"
                if key == "can_record_receipt":
                    cash = self.access("cash")
                    receipt = self.access("receipt", owners)
                    allowed = all(
                        cash[field]["editable"]
                        for field in (
                            "business_date",
                            "payer",
                            "summary",
                            "income",
                            "allocation_amount",
                            "receivable_id",
                        )
                    ) and all(receipt[field]["editable"] for field in ("amount", "received_on"))
                output[key] = bool(row[key] and allowed)
        return output

    def result(self, resource, value):
        if resource == "customer" and not isinstance(value, dict):
            value = {
                key: getattr(value, key, None)
                for key in (
                    *CUSTOMER_FIELDS,
                    "customer_id",
                    "version",
                    "created_at",
                    "sync_status",
                    "sync_error",
                )
            }
        if isinstance(value, dict) and "items" in value:
            result = {key: value[key] for key in ("count", "total") if key in value} | {
                "items": [self.result(resource, item) for item in value["items"]],
                "field_access": self.access(resource),
            }
            if "summary" in value:
                result["summary"] = (
                    value["summary"] if self.access(resource)["status"]["read"] == "full" else {}
                )
            return result
        return self.row(resource, value)


def project_projection(value, *, actor=None, projection=None, resource="invoice"):
    """Finite monetary project DTO: no source bodies, buyer tax, or originals."""
    if actor is not None and projection is None:
        context = finance_authorization(actor)
        if finance_workspace_allowed(actor, context=context):
            projection = FinanceProjection(actor, context=context, value=value)
    if "items" in value:
        return {key: value[key] for key in ("count", "summary") if key in value} | {
            "items": [
                project_projection(row, projection=projection, resource=resource)
                for row in value["items"]
            ]
        }
    output = {key: value[key] for key in TECHNICAL | PROJECT_FIELDS if key in value}
    for key in CHILDREN:
        if key in value:
            children = value[key]
            output[key] = (
                project_projection(children, projection=projection, resource=resource)
                if isinstance(children, dict)
                else [
                    project_projection(row, projection=projection, resource=resource)
                    for row in children
                ]
                if children is not None
                else None
            )
    actions = projection.row(resource, value) if projection is not None else {}
    for key in (
        "can_reverse",
        "can_allocate",
        "can_record_receipt",
        "can_create_invoice",
        "can_complete_zero",
        "can_retry",
    ):
        if key in value:
            output[key] = actions.get(key, False)
    if "history" in value:
        output["history"] = []
    return output


def finance_read(resource, *, refresh=False):
    """Enforce the resource gate before projecting fields on authorized domain records."""

    def decorate(function):
        @wraps(function)
        def read(actor, *args, **kwargs):
            context = require_finance_resource(actor, resource)
            value = function(actor, *args, **kwargs)
            if refresh:
                context = require_finance_resource(actor, resource)
            projection = FinanceProjection(actor, context=context, value=value)
            output = projection.result(resource, value)
            if isinstance(output, dict) and "items" in output and kwargs.get("project_id"):
                from ..models import Project

                owner = (
                    Project.objects.filter(pk=kwargs["project_id"])
                    .values_list("pm_id", flat=True)
                    .first()
                )
                output["field_access"] = projection.access(resource, (owner,))
            return output

        return read

    return decorate


def require_search(actor, resource, fields, *, project_id=None, context=None):
    """Explicitly reject hidden filters; fixed-project searches resolve their PM."""
    owner = None
    if project_id is not None:
        from ..models import Project

        owner = Project.objects.filter(pk=project_id).values_list("pm_id", flat=True).first()
    require_finance_fields(
        actor, resource, fields, action="view", owner_person_id=owner, context=context
    )


def require_payload(
    actor, resource, data, *, owners=(None,), aliases=None, protocol=(), context=None
):
    """Check only actual submitted keys, including every allocation line."""
    mapping = MAPS[resource] | (aliases or {})
    fixed = {"version", "idempotency_key", *protocol}
    context = context or require_finance_resource(actor, resource)
    fields = []

    def collect(row):
        for key, value in row.items():
            if key in fixed:
                continue
            if key == "allocations":
                for line in value or []:
                    collect(line)
            else:
                fields.append(mapping.get(key, "__unknown__"))

    collect(data)
    # Lines share resource, owners and context: one check per owner covers every key.
    for owner in owners:
        require_finance_fields(
            actor, resource, list(dict.fromkeys(fields)), owner_person_id=owner, context=context
        )
