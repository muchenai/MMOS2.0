"""Finance scope for standalone acceptance invoice to-dos.

A single acceptance has no approval group to scope against, so its visibility follows the
same project operations that gate the invoice ledger itself.
"""

from django.core.exceptions import PermissionDenied

from ..models import AcceptanceBillingRequest, ProjectWorkItem
from .access import visible_projects
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import operation_rows


def single_billing_work_rows(actor, *, authorization=None):
    """Work item ids the actor may see for standalone invoice to-dos."""
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    authorization = authorization or ProjectReadAuthorization(actor)
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        "annotation.view_settlement_invoice",
        "pm_id",
        authorization=authorization,
    )
    request_ids = list(
        AcceptanceBillingRequest.objects.filter(
            project__in=projects, batch__approval_group_member__isnull=True
        ).values_list("pk", flat=True)
    )
    if not request_ids:
        return ProjectWorkItem.objects.none().values("pk")
    return ProjectWorkItem.objects.filter(
        kind="ACCEPTANCE_BILLING_FINANCE",
        source_key__in=[f"billing-request:{pk}:finance" for pk in request_ids],
    ).values("pk")


def require_single_billing_finance(actor, request):
    """Reject the direct-API path when the actor lacks finance invoice access."""
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    authorization = ProjectReadAuthorization(actor)
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization).filter(pk=request.project_id),
        "annotation.view_settlement_invoice",
        "pm_id",
        authorization=authorization,
    )
    if not projects.exists():
        raise PermissionDenied
