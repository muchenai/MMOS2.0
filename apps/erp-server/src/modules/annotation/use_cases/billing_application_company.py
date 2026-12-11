"""Finance confirmation owns the invoice buyer independently of source snapshots."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import require_finance_fields, require_finance_workspace

from ..billing_application_schemas import BillingApplicationCompanyConfirm
from ..models import BillingApplicationEvent, CustomerCompany, ProjectWorkItem
from .customer_companies import company_for_customer, company_snapshot
from .finance_projection import FinanceProjection
from .quotations import fingerprint, lock_idempotency

BUYER_FIELDS = (
    "customer_full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
)
CONFIRM_FIELDS = (*BUYER_FIELDS, "payment_terms_days", "amount")


def confirmed_values(application):
    snapshot = (
        application.company_snapshot
        if application.company_confirmed_at or application.status == "INVOICED"
        else {}
    )
    return buyer_values(snapshot)


def buyer_values(snapshot):
    return {
        "customer_full_name": snapshot.get("full_name", ""),
        **{field: snapshot.get(field, "") for field in BUYER_FIELDS[1:]},
        "payment_terms_days": snapshot.get("payment_terms_days"),
    }


def confirmed_company_ready(application):
    company = application.company
    snapshot = application.company_snapshot
    return bool(
        application.company_confirmed
        and company is not None
        and company.status == "ACTIVE"
        and company.customer_id == application.customer_id
        and snapshot.get("company_id") == company.pk
        and snapshot.get("customer_id") == application.customer_id
        and str(snapshot.get("full_name", "")).strip()
        and str(snapshot.get("taxpayer_id", "")).strip()
    )


def require_confirmed_company(application):
    if not confirmed_company_ready(application):
        raise HttpError(409, "请财务确认有效公司主体及完整开票资料")
    return application.company


def confirmation_allowed(actor, members):
    access = FinanceProjection(actor).access(
        "invoice", tuple({member.batch.project.pm_id for member in members})
    )
    return all(access[field]["read"] == "full" for field in CONFIRM_FIELDS)


def require_confirmation_access(actor, members):
    from .billing_applications import require_application_access

    require_application_access(
        actor, members, finance=True, operation="annotation.create_settlement_invoice"
    )
    for owner in {member.batch.project.pm_id for member in members}:
        require_finance_fields(
            actor, "invoice", CONFIRM_FIELDS, action="view", owner_person_id=owner
        )
    if not confirmation_allowed(actor, members):
        raise PermissionDenied


def billing_application_companies(actor, application_id, *, search="", offset=0, limit=50):
    from django.shortcuts import get_object_or_404

    from ..models import BillingApplication
    from .billing_applications import application_members

    require_finance_workspace(actor)
    application = get_object_or_404(BillingApplication, pk=application_id)
    members = application_members(application)
    require_confirmation_access(actor, members)
    rows = CustomerCompany.objects.select_related("customer").filter(
        customer_id=application.customer_id, status="ACTIVE"
    )
    if search.strip():
        rows = rows.filter(
            Q(short_name__icontains=search.strip()) | Q(full_name__icontains=search.strip())
        )
    projection = FinanceProjection(actor)
    owners = tuple({member.batch.project.pm_id for member in members})
    items = []
    for company in rows.order_by("pk")[offset : offset + limit]:
        snapshot = company_snapshot(company)
        projected = projection.row(
            "invoice",
            {
                "customer_full_name": company.full_name,
                **{
                    field: snapshot[field]
                    for field in CONFIRM_FIELDS
                    if field not in {"amount", "customer_full_name"}
                },
            },
            inherited=owners,
        )
        items.append(
            {
                **snapshot,
                "full_name": projected.pop("customer_full_name"),
                **projected,
                "created_at": company.created_at,
                "updated_at": company.updated_at,
                "field_access": {
                    "full_name": projected["field_access"]["customer_full_name"],
                    **projected["field_access"],
                },
            }
        )
    return {"count": rows.count(), "items": items}


def buyer_for_confirmation(application, company_id, *, lock=False):
    if (
        application.status != "SUBMITTED"
        or application.invoices.exists()
        or application.total_amount <= 0
    ):
        raise HttpError(409, "申请已更新或已处理，请刷新")
    company = company_for_customer(application.customer_id, company_id, lock=lock)
    if (
        company.status != "ACTIVE"
        or not company.full_name.strip()
        or not company.taxpayer_id.strip()
    ):
        raise HttpError(409, "请选择有效且开票资料完整的公司主体")
    return company, company_snapshot(company)


@transaction.atomic
def billing_application_confirm_company(actor, application_id, data):
    from .acceptance_v2 import _actor
    from .billing_applications import application_out, application_work_evidence, lock_application

    actor = _actor(actor)
    payload = validated(BillingApplicationCompanyConfirm, data)
    require_finance_workspace(actor)
    application, members = lock_application(actor, application_id)
    require_confirmation_access(actor, members)
    digest = fingerprint(
        {"application_id": application_id, "action": "COMPANY_CONFIRMED", **payload}
    )
    lock_idempotency(actor, payload["idempotency_key"], "billing-application-action")
    existing = BillingApplicationEvent.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if existing:
        if existing.request_hash != digest:
            raise HttpError(409, "请求键已用于其他处理内容")
        return application_out(actor, application, finance=True)
    if application.version != payload["version"]:
        raise HttpError(409, "申请已更新或已处理，请刷新")
    company, snapshot = buyer_for_confirmation(application, payload["company_id"], lock=True)
    before = {
        "company_id": application.company_id,
        "company_snapshot": application.company_snapshot,
        "version": application.version,
    }
    application.company = company
    application.company_snapshot = snapshot
    application.company_confirmed_at = timezone.now()
    application.company_confirmed_by = actor
    application.version += 1
    application.save(
        update_fields=[
            "company",
            "company_snapshot",
            "company_confirmed_at",
            "company_confirmed_by",
            "version",
        ]
    )
    after = {
        "company_id": company.pk,
        "company_snapshot": application.company_snapshot,
        "version": application.version,
        "company_confirmed_at": application.company_confirmed_at.isoformat(),
        "company_confirmed_by_id": actor.pk,
    }
    BillingApplicationEvent.objects.create(
        application=application,
        actor=actor,
        action="COMPANY_CONFIRMED",
        before=before,
        after=after,
        idempotency_key=payload["idempotency_key"],
        request_hash=digest,
    )
    record_business_operation(
        actor=actor,
        action="billing_application.company_confirmed",
        object_type="billing_application",
        object_id=application.pk,
        before={key: value for key, value in before.items() if key != "company_snapshot"},
        after={key: value for key, value in after.items() if key != "company_snapshot"},
    )
    ProjectWorkItem.objects.filter(pk=application.finance_work_item_id).update(
        evidence=application_work_evidence(application)
    )
    return application_out(actor, application, finance=True)
