"""Explicit financial grants for tests exercising existing domain prerequisites."""

from granular_helpers import grant_operation
from modules.iam.finance_field_catalog import FINANCE_FIELDS


def grant_finance(person, *resources):
    grant_operation(person, "iam.access_finance")
    for resource in resources:
        for field in FINANCE_FIELDS[resource].values():
            for action in field.actions:
                grant_operation(person, field.code(action))


def business_values(value):
    """Compare the original DTO values while separately asserting new metadata."""
    if isinstance(value, list):
        return [business_values(item) for item in value]
    if isinstance(value, dict):
        return {key: business_values(item) for key, item in value.items() if key != "field_access"}
    return value


def saved_customer_model(actor, data, **kwargs):
    """Fixture helper: execute the public DTO command, then inspect persisted facts."""
    from modules.annotation import services
    from modules.annotation.models import Customer

    result = services.save_customer(actor, data, **kwargs)
    return Customer.objects.get(pk=result["customer_id"])
