"""Finite basic company display shared by public business projections."""

BASIC_COMPANY_FIELDS = frozenset(
    {
        "company_id",
        "company_code",
        "customer_id",
        "customer_code",
        "customer_name",
        "short_name",
        "full_name",
        "status",
    }
)


def basic_company_display(snapshot):
    return {key: value for key, value in snapshot.items() if key in BASIC_COMPANY_FIELDS}


def public_company_snapshots(value):
    """Approval history can contain a nested billing snapshot from older records."""
    if isinstance(value, list):
        return [public_company_snapshots(item) for item in value]
    if isinstance(value, dict):
        return {
            key: basic_company_display(item)
            if key == "company_snapshot" and isinstance(item, dict)
            else public_company_snapshots(item)
            for key, item in value.items()
        }
    return value
