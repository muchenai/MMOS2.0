"""Finance menu/form capabilities intersect existing actions with field rights."""

from django.core.exceptions import PermissionDenied

from modules.iam.services import (
    business_permission_dependencies,
    finance_authorization,
    finance_field_access,
    finance_workspace_allowed,
    part_time_settlement_actor,
)

CASH_CREATE_FIELDS = ("business_date", "payer", "summary")


def finance_capabilities(actor, result, *, scopes=None):
    context = finance_authorization(actor)
    allowed = finance_workspace_allowed(actor, context=context)
    fields = {
        resource: finance_field_access(actor, resource, context=context)
        for resource in (
            "customer",
            "invoice",
            # Workspace receipt/receivable filters and summary links read these maps.
            "receipt",
            "receivable",
            "cash",
            "cash_overview",
            "cash_balance",
            "bank",
            "contract",
            "finance_approval",
            "position_cost",
        )
    }
    from .banking.access import allowed as bank_allowed

    result["can_view_bank_accounts"] = bool(allowed and bank_allowed(actor, "view"))
    result["finance_access"] = allowed
    result["finance_fields"] = fields
    operations = result.get("operations", {})
    prefixes = (
        "annotation.create_settlement_",
        "annotation.reverse_settlement_",
        "annotation.allocate_settlement_",
        "integration.view_finance_approval",
        "integration.read_finance_approval",
    )
    customer_ops = (
        "view_customers",
        "create_customer",
        "edit_customer",
        "set_customer_status",
        "delete_customer",
        "manage_customers",
    )
    cash_ops = (
        "view_cash_journal",
        "create_cash_entry",
        "allocate_cash_entry",
        "manage_cash_journal",
    )
    for code in operations:
        if code.startswith(prefixes) or code in {
            "annotation." + key
            for key in (
                *customer_ops,
                *cash_ops,
                "view_settlement_invoice",
                "view_settlement_receipt",
                "view_settlement_receivable",
            )
        }:
            operations[code] &= allowed
    edits = {
        "annotation.create_customer": (
            "customer",
            ("customer_name",),
        ),
        "annotation.set_customer_status": ("customer", ("status",)),
        "annotation.allocate_cash_entry": ("cash", ("allocation_amount",)),
        "annotation.manage_cash_journal": ("cash", ("allocation_amount",)),
    }
    for code, (resource, required) in edits.items():
        if code in operations:
            operations[code] &= all(fields[resource][key]["editable"] for key in required)
    for code in ("annotation.edit_customer", "annotation.manage_customers"):
        if code in operations:
            operations[code] &= any(item["editable"] for item in fields["customer"].values())
    cash_inputs = allowed and all(fields["cash"][key]["editable"] for key in CASH_CREATE_FIELDS)
    cash_create = cash_inputs and any(
        fields["cash"][key]["editable"] for key in ("income", "expense")
    )
    cash_receipt = (
        cash_inputs
        and fields["cash"]["income"]["editable"]
        and fields["cash"]["receivable_id"]["editable"]
    )
    if "annotation.create_cash_entry" in operations:
        operations["annotation.create_cash_entry"] &= cash_create
    cash_allocate = allowed and fields["cash"]["allocation_amount"]["editable"]
    for key in (
        "can_create_cash",
        "can_allocate_cash",
        "can_manage_cash",
        "can_view_cash",
        "manage_customers",
        "can_manage_settlement",
        "can_record_receipt",
    ):
        if key in result:
            result[key] &= (
                cash_create
                if key == "can_create_cash"
                else cash_receipt
                if key == "can_record_receipt"
                else cash_allocate
                if key in {"can_allocate_cash", "can_manage_cash"}
                else allowed
            )
    if "manage_customers" in result and "annotation.manage_customers" in operations:
        result["manage_customers"] &= operations["annotation.manage_customers"]
    # These module grants are independent of generic finance access in both modes.
    # Resolve fresh authority, including when the caller carries stale permission caches.
    for capability in (
        "view_part_time_settlements_all",
        "reveal_part_time_identity",
        "link_part_time_settlement_person",
    ):
        code = "annotation." + capability
        try:
            part_time_settlement_actor(actor, capability=capability)
        except PermissionDenied:
            operations[code] = False
        else:
            operations[code] = True
    reveal_code = "annotation.reveal_part_time_identity"
    link_code = "annotation.link_part_time_settlement_person"
    if operations[link_code] or operations[reveal_code]:
        from modules.integration.services import part_time_settlement_is_finance

        is_finance = part_time_settlement_is_finance(actor)
        operations[link_code] &= is_finance
        operations[reveal_code] &= (
            is_finance or operations["annotation.view_part_time_settlements_all"]
        )
        if is_finance and not operations["annotation.view_part_time_settlements_all"]:
            attachment_ok = (
                fields["finance_approval"]["approval_type"]["read"] == "full"
                and fields["finance_approval"]["attachments"]["read"] == "full"
            )
            operations[reveal_code] &= attachment_ok
            operations[link_code] &= attachment_ok
    if allowed:
        from .operations.cash_balance import balance_capabilities

        balance = balance_capabilities(actor, context=context)
        if not balance["can_view_balance"] or any(
            fields["cash_balance"][k]["read"] != "full"
            for k in ("opening_date", "opening_amount", "current_balance")
        ):
            for field in ("balance", "balance_before", "balance_status"):
                fields["cash"][field] = {"read": "hidden", "editable": False, "exportable": False}
        result["can_view_cash_balance"] = balance["can_view_balance"]
        operations["annotation.view_cash_balance"] = balance["can_view_balance"]
        operations["annotation.confirm_cash_opening"] = balance["can_confirm_opening"]
        operations["annotation.correct_cash_opening"] = balance["can_correct_opening"]
        _settlement_actions(actor, operations, context)
    else:
        result["can_view_cash_balance"] = False
    for namespace in ("contracts", "position_costs"):
        if namespace in result:
            result[namespace] = {key: value and allowed for key, value in result[namespace].items()}
    if "manage_position_costs" in result:
        result["manage_position_costs"] &= allowed
    return result


def _scope_matches(scope, owner, person_id):
    return (
        scope == "all"
        or owner is not None
        and person_id is not None
        and (
            scope == "self"
            and owner == person_id
            or scope == "all_except_self"
            and owner != person_id
        )
    )


def _settlement_actions(actor, operations, context):
    from ..models import Project

    actions = {
        "annotation.create_settlement_invoice": (
            "invoice",
            ("invoice_no", "issued_on", "invoice_file"),
            ("amount",),
        ),
        "annotation.reverse_settlement_invoice": (
            "invoice",
            ("reason", "reversal_evidence_url"),
            (),
        ),
        "annotation.create_settlement_receipt": ("receipt", ("amount", "received_on"), ()),
        "annotation.allocate_settlement_receipt": ("receipt", ("amount",), ()),
    }
    if not any(operations.get(code) for code in actions):
        return
    owners = list(
        Project.objects.filter(is_legacy=False)
        .order_by()
        .values_list("pm_id", flat=True)
        .distinct()
    )
    access = {}
    for code, (resource, required, readable) in actions.items():
        if not operations.get(code):
            continue
        possible = False
        for owner in owners:
            if context.granular and not all(
                _scope_matches(context.scopes.get(dep), owner, context.person_id)
                for dep in (code, *business_permission_dependencies(code))
            ):
                continue
            key = (resource, owner)
            if key not in access:
                access[key] = finance_field_access(
                    actor, resource, owner_person_id=owner, context=context
                )
            if all(access[key][field]["editable"] for field in required) and all(
                access[key][field]["read"] == "full" for field in readable
            ):
                possible = True
                break
        operations[code] = possible
