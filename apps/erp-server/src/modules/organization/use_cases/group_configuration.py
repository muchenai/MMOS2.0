from django.db.models import Q

from ..models import Organization


def group_company_valid(company_id):
    return Organization.objects.filter(
        pk=company_id,
        organization_type="COMPANY",
        parent__isnull=True,
        company__isnull=True,
        status="ACTIVE",
    ).exists()


def group_department_valid(company_id, department_id):
    return Organization.objects.filter(
        pk=department_id, company_id=company_id, organization_type="DEPARTMENT", status="ACTIVE"
    ).exists()


def group_department_options(company_id, search, limit=50):
    return [
        {"id": row.pk, "label": row.organization_name}
        for row in Organization.objects.filter(
            company_id=company_id, organization_type="DEPARTMENT", status="ACTIVE"
        )
        .filter(Q(organization_name__icontains=search) | Q(organization_code__icontains=search))
        .order_by("organization_id")[:limit]
    ]
