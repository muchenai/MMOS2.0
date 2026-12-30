"""Fixed-project monetary read entries, independent of financial workspace grants."""

from django.shortcuts import get_object_or_404

from . import settlements
from .access import project_for_actor
from .finance_projection import project_projection
from .project_read_authorization import ProjectReadAuthorization
from .settlement_access import require_operation
from .settlement_scope import project_scoped_settlements


def _project(actor, project_id, code):
    actor = settlements._actor(actor)
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(actor, project_id, authorization=authorization)
    require_operation(actor, project, code)
    return actor, authorization


@project_scoped_settlements()
def project_settlement_invoices(actor, project_id, *, search="", offset=0, limit=50):
    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    return _project_output(
        actor,
        settlements._read_settlement_invoices(
            actor, project_id=project_id, search=search, offset=offset, limit=limit
        ),
    )


@project_scoped_settlements()
def project_settlement_invoice_detail(actor, project_id, invoice_id):
    actor, authorization = _project(actor, project_id, "annotation.view_settlement_invoice")
    row = get_object_or_404(
        settlements._invoice_read_rows(actor, authorization, project_id=project_id), pk=invoice_id
    )
    return _project_output(
        actor,
        settlements._invoice_out(
            actor,
            row,
            authorization=authorization,
            lines=row.list_allocations,
            paid=row.has_posted_payment,
        ),
    )


def project_settlement_receipts(actor, project_id, *, search="", offset=0, limit=50):
    actor, _ = _project(actor, project_id, "annotation.view_settlement_receipt")
    return _project_output(
        actor,
        settlements._read_settlement_receipts(
            actor, project_id=project_id, search=search, offset=offset, limit=limit
        ),
        resource="receipt",
    )


def project_settlement_receipt_detail(actor, project_id, receipt_id):
    actor, authorization = _project(actor, project_id, "annotation.view_settlement_receipt")
    row = get_object_or_404(
        settlements._receipt_read_rows(actor, authorization, project_id=project_id), pk=receipt_id
    )
    return _project_output(
        actor, settlements._receipt_read_out(actor, row, authorization), resource="receipt"
    )


def project_settlement_receivables(
    actor, project_id, *, search="", outstanding_only=False, offset=0, limit=50
):
    actor, _ = _project(actor, project_id, "annotation.view_settlement_receivable")
    return _project_output(
        actor,
        settlements._read_settlement_receivables(
            actor,
            project_id=project_id,
            search=search,
            outstanding_only=outstanding_only,
            offset=offset,
            limit=limit,
        ),
    )


def project_billing_requests(actor, project_id, *, search="", status=None, offset=0, limit=50):
    from .acceptance_billing import _read_billing_requests

    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    return _project_output(
        actor,
        _read_billing_requests(
            actor, project_id=project_id, search=search, status=status, offset=offset, limit=limit
        ),
    )


def project_billing_request_detail(actor, project_id, request_id):
    from django.http import Http404

    from .acceptance_billing import _read_billing_requests

    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    result = _read_billing_requests(actor, project_id=project_id, billing_request_id=request_id)
    if not result["items"]:
        raise Http404
    return _project_output(actor, result["items"][0])


def project_finance_groups(actor, project_id, *, search="", offset=0, limit=50):
    from .acceptance_groups import _read_acceptance_groups

    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    return _project_output(
        actor,
        _read_acceptance_groups(
            actor, finance=True, project_id=project_id, search=search, offset=offset, limit=limit
        ),
    )


def project_finance_group_detail(actor, project_id, group_id):
    from ..models import AcceptanceApprovalGroup
    from .acceptance_groups import group_out

    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    group = get_object_or_404(
        AcceptanceApprovalGroup.objects.filter(members__batch__project_id=project_id)
        .distinct()
        .select_related("handoff"),
        pk=group_id,
    )
    return _project_output(actor, group_out(actor, group, finance=True, include_invoice_facts=True))


def _project_output(actor, value, *, resource="invoice"):
    return project_projection(value, actor=actor, resource=resource)
