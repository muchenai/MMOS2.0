"""Only reviewed canonical approval facts can cross the human response boundary."""

from django.core.exceptions import PermissionDenied

APPLICATION = (
    "serial_number",
    "reason",
    "requested_amount",
    "source_status",
    "reverted",
    "payment_date",
)
PAYMENT = ("source_line_no", "project_name", "project_code", "reason", "amount")
TRANSPORT = (
    "id",
    "version",
    "read_status",
    "read_at",
    "last_attempt_at",
    "last_success_at",
    "failure_reason",
    "can_retry",
    "created_at",
    "updated_at",
)


def original_allowed(record, access):
    from .finance_approval_content import stored_content_known

    application = record.application
    # Only configured IDs and finite canonical structures prove original content.
    if not isinstance(application, dict):
        return False
    source_times = (
        {"source_start_time", "source_end_time"}
        if record.approval_type == "PROJECT_PAYMENT"
        else set()
    )
    if any(
        application.get(key) is not None
        and (type(application[key]) is not int or application[key] < 0)
        for key in source_times
    ):
        return False
    details = application.get("payment_details", [])
    if not isinstance(details, list):
        return False
    return bool(
        not (set(application) - {*APPLICATION, *source_times, "payment_details", "fields"})
        and stored_content_known(record)
        and all(
            isinstance(row, dict)
            and not set(row) - set(PAYMENT)
            and all(_payment_value(key, value) for key, value in row.items())
            for row in details
        )
        and all(
            value is None or (type(value) is bool if key == "reverted" else isinstance(value, str))
            for key, value in application.items()
            if key in APPLICATION
        )
        and access["attachments"]["exportable"]
    )


def require_original(actor, record):
    from modules.iam.services import finance_field_access, require_finance_workspace

    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "finance_approval", context=context)
    if not original_allowed(record, access):
        raise PermissionDenied
    return access


def _payment_value(key, value):
    return (
        (type(value) is int and value > 0)
        if key == "source_line_no"
        else value is None or isinstance(value, str)
    )


def application_out(application, access):
    application = application if isinstance(application, dict) else {}
    result = {}
    for key in APPLICATION:
        value = application.get(key)
        valid = type(value) is bool if key == "reverted" else isinstance(value, str)
        result[key] = value if valid and access[key]["read"] == "full" else None
    result["payment_details"] = []
    rows = application.get("payment_details")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        result["payment_details"].append(
            {
                key: row.get(key)
                if _payment_value(key, row.get(key))
                and access["payment_amount" if key == "amount" else key]["read"] == "full"
                else None
                for key in PAYMENT
            }
            | {"field_access": access}
        )
    return result | {"source_fields_status": "unavailable", "field_access": access}


def record_out(raw, access):
    visible = all(
        access[key]["read"] == "full"
        for key in ("approved_amount", "paid_amount", "unpaid_amount", "currency")
    )
    settlement = {
        key: raw.get(key) if visible else None
        for key in (
            "offset_amount",
            "net_paid_amount",
            "repaid_amount",
            "outstanding_amount",
            "settlement_conflict",
        )
    }
    return {
        **settlement,
        **{key: raw[key] for key in TRANSPORT if key in raw},
        **{
            key: raw[key] if access[key]["read"] == "full" else None for key in access if key in raw
        },
        "field_access": access,
    }
