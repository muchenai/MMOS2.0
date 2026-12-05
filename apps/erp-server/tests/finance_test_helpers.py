"""Explicit financial grants for tests exercising existing domain prerequisites."""

from tests.granular_helpers import grant_operation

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
    """Create unified identity, then install explicit historical source facts for tests."""
    from modules.annotation import services
    from modules.annotation.models import Customer

    historical_fields = {
        "customer_full_name",
        "taxpayer_id",
        "invoice_project_name",
        "tax_classification_code",
        "payment_terms_days",
        "status",
    }
    payload = {key: value for key, value in data.items() if key not in historical_fields}
    if kwargs.get("customer_id") is None and "project_prefix" not in payload:
        from hashlib import sha256

        payload["project_prefix"] = (
            "T" + sha256(payload["customer_name"].encode()).hexdigest()[:15].upper()
        )
    result = services.save_customer(actor, payload, **kwargs)
    customer = Customer.objects.get(pk=result["customer_id"])
    supplied = historical_fields & data.keys()
    for field in supplied:
        setattr(customer, field, data[field])
    if supplied:
        customer.save(update_fields=supplied)
    return customer


def attach_company(project):
    from modules.annotation.models import CustomerCompany

    if project.company_id:
        return project.company
    company, _ = CustomerCompany.objects.get_or_create(
        customer=project.customer,
        taxpayer_id=project.customer.taxpayer_id or f"TEST-TAX-{project.customer_id}",
        defaults={
            "company_code": f"TEST-COMPANY-{project.customer_id}",
            "short_name": "测试主体",
            "full_name": project.customer.customer_full_name or "测试公司",
            "invoice_project_name": project.customer.invoice_project_name,
            "tax_classification_code": project.customer.tax_classification_code,
            "payment_terms_days": project.customer.payment_terms_days,
        },
    )
    project.company = company
    project.save(update_fields=["company"])
    return company
