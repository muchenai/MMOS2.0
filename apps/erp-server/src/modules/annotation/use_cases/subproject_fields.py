"""Whitelisted child edits; original parent evidence remains separate."""

from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import Customer
from .application_people import role_snapshots


def editable_snapshot(base, values):
    changes = dict(values)
    changes.update(role_snapshots(changes, existing=base))
    if "customer_id" in changes:
        if changes["customer_id"] is None:
            changes.update(customer_name="", customer_code="")
        else:
            customer = get_object_or_404(Customer, pk=changes["customer_id"])
            if customer.status != "ACTIVE" or not customer.project_prefix:
                raise HttpError(422, "客户须有效且已配置项目编号前缀")
            changes.update(
                customer_name=customer.customer_name, customer_code=customer.customer_code
            )
    if "start_date" in changes:
        value = changes["start_date"]
        changes["start_date"] = value.isoformat() if value else None
    return {**base, **changes}


def fields_complete(row):
    if not row.details.get("ordinary_fields_required"):
        return True
    return all(
        row.snapshot.get(name) and str(row.snapshot[name]).strip()
        for name in ("customer_id", "task_type", "start_date")
    )


def quote_confirmed(row):
    return not row.details.get("editable_fields_version") or bool(
        row.snapshot.get("customer_id")
        and row.details.get("quotation_customer_id") == row.snapshot["customer_id"]
    )
