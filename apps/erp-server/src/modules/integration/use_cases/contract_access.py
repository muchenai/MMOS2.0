"""Fresh contract permissions and company boundary, never project grants."""

from django.core.exceptions import PermissionDenied

from modules.hr.models import Person
from modules.iam.models import User
from modules.iam.services import active_person_id, business_permission_scope, person_access_ended


def authorize_contract(actor, code):
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    user = User.objects.filter(
        pk=getattr(actor, "pk", None),
        is_active=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if user is None or person_access_ended(user.pk):
        raise PermissionDenied
    if user.is_superuser:
        return user, None
    if business_permission_scope(user, code) != "all":
        raise PermissionDenied
    person = Person.objects.filter(
        pk=active_person_id(user),
        status="ACTIVE",
        person_type="INTERNAL",
        company__organization_type="COMPANY",
        company__status="ACTIVE",
    ).first()
    if person is None:
        raise PermissionDenied
    return user, person.company_id


def contract_capabilities(actor):
    codes = {
        "view": "annotation.view_contracts",
        "configure": "integration.configure_contract_sources",
        "delete": "integration.delete_contract_sources",
        "sync": "integration.sync_contracts",
        "retry": "integration.retry_contract_sync",
        "history": "integration.view_contract_sync",
    }
    decisions = _contract_decisions(actor, codes.values())
    return {name: decisions[code] is not None for name, code in codes.items()}


def _contract_decisions(actor, codes):
    """Fresh call-local decisions only; mutations still call authorize_contract after locks."""
    from modules.iam.services import require_finance_workspace

    result = dict.fromkeys(codes)
    try:
        context = require_finance_workspace(actor)
    except PermissionDenied:
        return result
    user = User.objects.filter(
        pk=context.actor_id,
        is_active=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
    ).first()
    if user is None or person_access_ended(user.pk):
        return result
    if user.is_superuser:
        return dict.fromkeys(result, (user, None))
    if not context.granular:
        return result
    person = Person.objects.filter(
        pk=context.person_id,
        status="ACTIVE",
        person_type="INTERNAL",
        company__organization_type="COMPANY",
        company__status="ACTIVE",
    ).first()
    if person is not None:
        for code in result:
            if context.scopes.get(code) == "all":
                result[code] = (user, person.company_id)
    return result


def authorize_contract_configuration_read(actor):
    """Deletion requires identifying the exact configuration and its version."""
    try:
        return authorize_contract(actor, "integration.configure_contract_sources")
    except PermissionDenied:
        return authorize_contract(actor, "integration.delete_contract_sources")


def contract_source_page(actor, mode, *, offset=0, limit=50):
    """Return a bounded, independently authorized source selection with its total."""
    from ..models import ContractSource
    from .contract_configuration import list_contract_sources
    from .contract_sync import list_contract_sync_sources

    codes = {
        "configure": "integration.configure_contract_sources",
        "sync": "integration.sync_contracts",
        "history": "integration.view_contract_sync",
    }
    if (
        mode not in codes
        or type(offset) is not int
        or type(limit) is not int
        or offset < 0
        or not 1 <= limit <= 100
    ):
        raise ValueError("contract_query_invalid")
    _, company_id = (
        authorize_contract_configuration_read(actor)
        if mode == "configure"
        else authorize_contract(actor, codes[mode])
    )
    rows = ContractSource.objects.filter(
        company__organization_type="COMPANY", company__status="ACTIVE", deleted_at__isnull=True
    ).order_by("pk")
    if company_id is not None:
        rows = rows.filter(company_id=company_id)
    if mode == "configure":
        items = list_contract_sources(actor, offset=offset, limit=limit)
    elif mode == "history":
        items = list_contract_sync_sources(actor, offset=offset, limit=limit)
    else:
        items = [
            {"id": row.pk, "company_id": row.company_id} for row in rows[offset : offset + limit]
        ]
    return {"items": items, "count": rows.count(), "offset": offset, "limit": limit}
