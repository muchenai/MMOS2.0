"""PMO owns invoice composition; finance acts on one locked, immutable instruction."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import islice

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import DecimalField, F, Func, JSONField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import require_finance_workspace
from modules.organization.services import lock_structure_mutation

from ..billing_application_schemas import BillingApplicationAction, BillingApplicationCreate
from ..company_snapshots import basic_company_display, public_company_snapshots
from ..models import (
    AcceptanceBatch,
    AcceptanceBillingRequest,
    AcceptanceEvent,
    BillingApplication,
    BillingApplicationEvent,
    BillingApplicationMember,
    Customer,
    CustomerCompany,
    InvoiceAllocation,
    ProjectWorkItem,
)
from .acceptance_billing import _allocated
from .acceptance_company import (
    CompanyReadFacts,
    billing_company_values,
    require_billing_company,
    require_frozen_company,
    require_invoice_company,
    resolved_company_facts,
)
from .acceptance_v2 import _actor
from .access import project_for_actor, visible_projects
from .company_history import resolved_attribution
from .customer_companies import company_snapshot
from .finance_projection import FinanceProjection, require_payload, require_search
from .project_read_authorization import ProjectReadAuthorization
from .quotations import fingerprint, lock_idempotency
from .settlement_access import operation_allowed, operation_rows

MANAGE = "annotation.manage_billing_applications"
BUYER_FIELDS = (
    "customer_full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
)
ZERO = Decimal("0.00")


def legacy_confirmation_source(batch, *, events=None):
    """V1 billing cites the actual customer confirmation; it never invents an approval."""
    event = (
        max(
            (
                event
                for event in events
                if event.action == "CONFIRM" and event.after.get("status") == "ACCEPTED"
            ),
            key=lambda event: event.pk,
            default=None,
        )
        if events is not None
        else batch.events.filter(action="CONFIRM", after__status="ACCEPTED").order_by("-pk").first()
    )
    if (
        event is None
        or not batch.confirmed_on
        or not batch.evidence_url
        or event.after.get("confirmed_on") != batch.confirmed_on.isoformat()
        or event.after.get("evidence_url") != batch.evidence_url
        or not batch.project.pm_id
        or not batch.project.customer_id
    ):
        return None
    try:
        amount = Decimal(event.after["amount"])
    except (KeyError, TypeError, InvalidOperation):
        return None
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999999999.99"):
        return None
    return event


def ensure_billing_snapshot(actor, batch):
    """Create only the accepted source fact, never a finance instruction or work item."""
    company = require_frozen_company(batch, batch.project)
    existing = AcceptanceBillingRequest.objects.select_for_update().filter(batch=batch).first()
    if existing is not None:
        require_billing_company(existing, expected_company=company)
        return existing
    if batch.workflow_version == 1:
        event = legacy_confirmation_source(batch)
        if event is None:
            raise HttpError(409, "历史验收确认依据不完整，请先核对原客户确认记录")
        request = AcceptanceBillingRequest.objects.create(
            batch=batch,
            project=batch.project,
            customer_id=company.customer_id,
            company=company,
            company_snapshot=resolved_company_facts(batch)[1],
            pm_id=batch.project.pm_id,
            project_code=batch.project.project_code,
            project_name=batch.project.project_name,
            customer_name=batch.project.customer.customer_name,
            **billing_company_values(company),
            pm_name=batch.project.pm.name,
            # V1 never had a numbered acceptance. Preserve that absence and its batch id.
            acceptance_no=batch.acceptance_no or "",
            amount=Decimal(event.after["amount"]),
            current_target_amount=batch.amount,
            is_final=batch.is_final,
            approved_at=event.recorded_at,
            source_event=event,
            created_by=actor,
        )
        require_billing_company(request, expected_company=company)
        return request
    event = batch.events.filter(action="APPROVE").order_by("-pk").first()
    snapshot = event.after.get("billing_snapshot") if event else None
    if not snapshot or not batch.approved_at or not batch.acceptance_no:
        raise HttpError(409, "验收审核事实不完整，请核对历史记录")
    request = AcceptanceBillingRequest.objects.create(
        batch=batch,
        project_id=batch.project_id,
        customer_id=company.customer_id,
        company=company,
        company_snapshot=resolved_company_facts(batch)[1],
        pm_id=snapshot["pm_id"],
        project_code=snapshot["project_code"],
        project_name=snapshot["project_name"],
        customer_name=snapshot["customer_name"],
        **billing_company_values(company),
        pm_name=snapshot["pm_name"],
        acceptance_no=snapshot["acceptance_no"],
        amount=Decimal(snapshot["amount"]),
        current_target_amount=batch.amount,
        is_final=snapshot["is_final"],
        period_start=date.fromisoformat(snapshot["period_start"])
        if snapshot.get("period_start")
        else None,
        period_end=date.fromisoformat(snapshot["period_end"])
        if snapshot.get("period_end")
        else None,
        approved_at=datetime.fromisoformat(snapshot["approved_at"]),
        evidence_file_id=snapshot.get("evidence_file_id"),
        source_event=event,
        created_by=actor,
    )
    require_billing_company(request, expected_company=company)
    return request


def application_members(application):
    return list(application_member_rows(application.members.all()))


def application_member_rows(rows):
    return rows.select_related(
        "batch__project",
        "batch__company",
        "billing_request__company",
        "billing_request__batch__project",
        "billing_request__batch__company",
        "billing_request__batch__approval_group_member__group__company",
    ).order_by("batch_id")


def member_company_records(members):
    records = []
    for member in members:
        request = member.billing_request
        records.extend((member.batch, request, request.batch))
        old_member = getattr(request.batch, "approval_group_member", None)
        if old_member is not None:
            records.append(old_member.group)
    return records


def require_application_access(actor, members, *, finance=False, operation=None):
    if finance:
        require_finance_workspace(actor)
    authorization = ProjectReadAuthorization(actor)
    projects = {member.batch.project_id: member.batch.project for member in members}
    permitted = set(
        visible_projects(actor, authorization=authorization)
        .filter(pk__in=projects)
        .values_list("pk", flat=True)
    )
    operation = operation or ("annotation.view_settlement_invoice" if finance else MANAGE)
    if (
        not projects
        or permitted != set(projects)
        or any(
            not operation_allowed(actor, project, operation, authorization=authorization)
            for project in projects.values()
        )
    ):
        raise PermissionDenied
    return authorization


def scoped_application_rows(actor, *, finance=False):
    if finance:
        require_finance_workspace(actor)
    authorization = ProjectReadAuthorization(actor)
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        "annotation.view_settlement_invoice" if finance else MANAGE,
        "pm_id",
        authorization=authorization,
    )
    inaccessible = BillingApplicationMember.objects.exclude(batch__project__in=projects).values(
        "application_id"
    )
    return (
        BillingApplication.objects.exclude(pk__in=inaccessible)
        .filter(members__isnull=False)
        .distinct()
    )


def lock_application(actor, application_id, *, operation="annotation.create_settlement_invoice"):
    """Caller owns transaction; project -> batch -> application -> buyer -> request locks."""
    lock_structure_mutation()
    pointer = get_object_or_404(BillingApplication, pk=application_id)
    project_ids = sorted(set(pointer.members.values_list("batch__project_id", flat=True)))
    projects = {pk: project_for_actor(actor, pk, lock=True) for pk in project_ids}
    list(
        AcceptanceBatch.objects.select_for_update()
        .filter(billing_application_members__application=pointer)
        .order_by("pk")
    )
    application = BillingApplication.objects.select_for_update().get(pk=application_id)
    members = application_members(application)
    for member in members:
        member.batch.project = projects[member.batch.project_id]
    require_application_access(actor, members, operation=operation)
    # Customer finance synchronization locks buyer first, then pending requests.
    # Follow that order to avoid a cycle when a buyer edit races an invoice.
    application.customer = Customer.objects.select_for_update().get(pk=application.customer_id)
    company, _ = resolved_company_facts(application)
    if company is not None:
        locked_company = CustomerCompany.objects.select_for_update().get(pk=company.pk)
        if application.company_id is not None:
            application.company = locked_company
    requests = {
        r.pk: r
        for r in AcceptanceBillingRequest.objects.select_for_update()
        .filter(pk__in=[m.billing_request_id for m in members])
        .order_by("pk")
    }
    for member in members:
        member.billing_request = requests[member.billing_request_id]
    return application, members


def current_target(request):
    return (
        request.current_target_amount
        if request.current_target_amount is not None
        else request.amount
    )


def billing_company_matches(request, company, *, company_facts=None):
    """Read-only equivalent of the company relation guards, including reviewed history."""
    batch = request.batch
    resolve = company_facts.resolve if company_facts else resolved_company_facts
    attribution = company_facts.attribution if company_facts else resolved_attribution
    subject, snapshot = resolve(request)
    batch_subject, batch_snapshot = resolve(batch)
    if (
        subject is None
        or batch_subject is None
        or subject.pk != company.pk
        or batch_subject.pk != company.pk
        or snapshot.get("company_id") != company.pk
        or batch_snapshot.get("company_id") != company.pk
        or snapshot.get("customer_id") != company.customer_id
        or batch_snapshot.get("customer_id") != company.customer_id
        or request.project_id != batch.project_id
        or batch.project.company_id != company.pk
        or batch.project.customer_id != company.customer_id
        or (request.customer_id != company.customer_id and attribution(request) is None)
    ):
        return False
    old_member = getattr(batch, "approval_group_member", None)
    if old_member is not None:
        old_subject, old_snapshot = resolve(old_member.group)
        if (
            old_subject is None
            or old_subject.pk != company.pk
            or old_snapshot.get("company_id") != company.pk
            or old_snapshot.get("customer_id") != company.customer_id
            or old_member.snapshot.get("project_id") != request.project_id
        ):
            return False
    return True


def application_snapshots_current(
    application, members, customer, *, allocated=None, company_facts=None
):
    """Compare current facts, accepting batch-loaded dependencies for read projections."""
    allocated = (
        allocated
        if allocated is not None
        else dict(
            InvoiceAllocation.objects.filter(
                batch_id__in=[member.batch_id for member in members], invoice__status="ISSUED"
            )
            .values("batch_id")
            .annotate(total=Sum("amount"))
            .values_list("batch_id", "total")
        )
    )
    resolve = company_facts.resolve if company_facts else resolved_company_facts
    company, frozen = resolve(application)
    if (
        not members
        or company is None
        or company.status != "ACTIVE"
        or frozen.get("company_id") != company.pk
        or frozen.get("customer_id") != company.customer_id
        or company.customer_id != application.customer_id
    ):
        return False
    if application.total_amount > 0 and (
        not company.full_name.strip() or not company.taxpayer_id.strip()
    ):
        return False
    return sum(
        (member.target_amount for member in members), ZERO
    ) == application.total_amount and all(
        member.active
        and member.batch.status == "ACCEPTED"
        and member.billing_request.batch_id == member.batch_id
        and member.batch.project.customer_id == application.customer_id
        and billing_company_matches(member.billing_request, company, company_facts=company_facts)
        and member.snapshot.get("company_id") == company.pk
        and current_target(member.billing_request)
        == Decimal(member.snapshot["current_target_amount"])
        and allocated.get(member.batch_id, ZERO) == Decimal(member.snapshot["prior_invoice_total"])
        and all(
            billing_company_values(company)[key] == member.snapshot[key] for key in BUYER_FIELDS
        )
        and company.payment_terms_days == member.snapshot.get("payment_terms_days")
        for member in members
    )


def validate_application_targets(application, members):
    if application.status != "SUBMITTED" or not members or application.invoices.exists():
        raise HttpError(409, "申请已处理，请刷新后重试")
    customer = Customer.objects.select_for_update().get(pk=application.customer_id)
    company = require_invoice_company(application)
    for member in members:
        require_billing_company(member.billing_request, expected_company=company)
    if application.total_amount > 0 and (
        not company.full_name.strip() or not company.taxpayer_id.strip()
    ):
        raise HttpError(409, "购方抬头和纳税人识别号未完善，请反馈开票问题，由 PMO 核对")
    if not application_snapshots_current(application, members, customer):
        raise HttpError(409, "申请金额或购方信息已变化，请反馈开票问题，由 PMO 重新安排")


def application_out(actor, application, *, finance=False, project_read=False):
    members = application_members(application)
    authorization = require_application_access(
        actor,
        members,
        finance=finance,
        operation="annotation.view_settlement_invoice" if project_read else None,
    )
    can_finance = finance and all(
        operation_allowed(
            actor,
            member.batch.project,
            "annotation.create_settlement_invoice",
            authorization=authorization,
        )
        for member in members
    )
    invoice = application.invoices.order_by("-pk").first()
    pending = application.status == "SUBMITTED" and invoice is None
    company, frozen_company = resolved_company_facts(application)
    needs_reconfirmation = pending and not application_snapshots_current(
        application, members, application.customer
    )
    value = {
        "id": application.pk,
        "company_id": company.pk if company else None,
        "company_snapshot": basic_company_display(frozen_company),
        "company_current_status": company.status if company else None,
        "version": application.version,
        "status": application.status,
        "customer_id": application.customer_id,
        "customer_name": members[0].snapshot["customer_name"],
        "total_amount": application.total_amount,
        "submitted_by_id": application.submitted_by_id,
        "submitted_at": application.submitted_at,
        "reason": application.reason,
        "closed_reason": application.closed_reason,
        "invoice_id": invoice.pk if invoice else None,
        "can_cancel": not finance and not project_read and pending,
        "can_return": can_finance and pending,
        "can_create_invoice": can_finance
        and pending
        and not needs_reconfirmation
        and application.total_amount > 0,
        "can_complete_zero": can_finance
        and pending
        and not needs_reconfirmation
        and application.total_amount == 0,
        "needs_reconfirmation": needs_reconfirmation,
        "reconfirmation_reason": "申请金额或购方资料已变化，请反馈开票问题，由 PMO 核对后重新安排"
        if needs_reconfirmation
        else "",
        "members": [
            {
                **public_company_snapshots(member.snapshot),
                "batch_id": member.batch_id,
                "acceptance_id": member.batch_id,
                "billing_request_id": member.billing_request_id,
                "target_amount": member.target_amount,
            }
            for member in members
        ],
        "application_history": list(
            application.history.order_by("pk").values(
                "id", "action", "reason", "actor_id", "created_at"
            )
        ),
    }
    if project_read:
        from .finance_projection import project_projection

        result = project_projection(value, actor=actor)
        for member, source in zip(result["members"], value["members"], strict=True):
            member["target_amount"] = source["target_amount"]
        result.update(
            can_cancel=False,
            can_return=False,
            can_create_invoice=False,
            can_complete_zero=False,
            application_history=[],
            needs_reconfirmation=False,
            reconfirmation_reason="",
        )
        return result
    return FinanceProjection(actor, value=value).result("invoice", value) if finance else value


def project_billing_application_detail(actor, project_id, application_id):
    from .project_finance_reads import _project

    actor, _ = _project(actor, project_id, "annotation.view_settlement_invoice")
    application = get_object_or_404(
        BillingApplication.objects.filter(members__batch__project_id=project_id).distinct(),
        pk=application_id,
    )
    return application_out(actor, application, project_read=True)


def billing_application_detail(actor, application_id, *, finance=False):
    actor = _actor(actor)
    return application_out(
        actor, get_object_or_404(BillingApplication, pk=application_id), finance=finance
    )


def billing_applications(
    actor, *, finance=False, status=None, project_id=None, search="", offset=0, limit=50
):
    actor = _actor(actor)
    rows = scoped_application_rows(actor, finance=finance)
    if finance and search.strip():
        require_search(
            actor, "invoice", ("project_name", "project_code", "acceptance_no", "customer_name")
        )
    if status:
        if finance:
            require_search(actor, "invoice", ("status",))
        rows = rows.filter(status=status)
    if project_id is not None:
        rows = rows.filter(members__batch__project_id=project_id)
    if search.strip():
        rows = rows.filter(
            Q(members__snapshot__project_name__icontains=search.strip())
            | Q(members__snapshot__project_code__icontains=search.strip())
            | Q(members__snapshot__acceptance_no__icontains=search.strip())
            | Q(members__snapshot__customer_name__icontains=search.strip())
        )
    rows = rows.distinct().order_by("-pk")
    return {
        "count": rows.count(),
        **({"field_access": FinanceProjection(actor).access("invoice")} if finance else {}),
        "items": [
            application_out(actor, row, finance=finance) for row in rows[offset : offset + limit]
        ],
    }


def _json_id(field):
    return Func(F(field), function="to_jsonb", output_field=JSONField())


def _direct_candidate_eligibility():
    """The direct-relation equivalent of the read-only company guards."""
    company = (
        Q(company__status="ACTIVE")
        & Q(company_snapshot__company_id=_json_id("company_id"))
        & Q(company_snapshot__customer_id=_json_id("company__customer_id"))
        & Q(company_id=F("project__company_id"))
        & Q(company__customer_id=F("project__customer_id"))
    )
    request = (
        Q(billing_request__company_id=F("company_id"))
        & Q(billing_request__company_snapshot__company_id=_json_id("company_id"))
        & Q(billing_request__company_snapshot__customer_id=_json_id("company__customer_id"))
        & Q(billing_request__project_id=F("project_id"))
        & Q(billing_request__customer_id=F("company__customer_id"))
    )
    group = (
        Q(approval_group_member__group__company_id=F("company_id"))
        & Q(approval_group_member__group__company_snapshot__company_id=_json_id("company_id"))
        & Q(
            approval_group_member__group__company_snapshot__customer_id=_json_id(
                "company__customer_id"
            )
        )
        & Q(approval_group_member__snapshot__project_id=_json_id("billing_request__project_id"))
    )
    return company & (
        Q(billing_request__isnull=True)
        | (request & (Q(approval_group_member__isnull=True) | group))
    )


def _legacy_candidate_ids(rows):
    """Validate bounded historical facts before count/page without loading full histories."""
    source = (
        rows.select_related(
            "project",
            "company",
            "billing_request__company",
            "approval_group_member__group__company",
        )
        .order_by("pk")
        .iterator(chunk_size=100)
    )
    eligible = []
    while batches := list(islice(source, 100)):
        records = list(batches)
        for batch in batches:
            request = getattr(batch, "billing_request", None)
            if request is not None:
                request.batch = batch
                records.append(request)
            member = getattr(batch, "approval_group_member", None)
            if member is not None:
                records.append(member.group)
        facts = CompanyReadFacts(records)
        legacy_ids = [batch.pk for batch in batches if batch.workflow_version == 1]
        latest = (
            AcceptanceEvent.objects.filter(
                batch_id=OuterRef("batch_id"), action="CONFIRM", after__status="ACCEPTED"
            )
            .order_by("-pk")
            .values("pk")[:1]
        )
        confirmations = {
            event.batch_id: event
            for event in AcceptanceEvent.objects.filter(batch_id__in=legacy_ids)
            .annotate(_latest_confirmation=Subquery(latest))
            .filter(pk=F("_latest_confirmation"))
        }
        for batch in batches:
            event = confirmations.get(batch.pk)
            if (
                batch.workflow_version == 1
                and legacy_confirmation_source(batch, events=[event] if event else []) is None
            ):
                continue
            company, frozen = facts.resolve(batch)
            if (
                company is None
                or company.status != "ACTIVE"
                or frozen.get("company_id") != company.pk
                or frozen.get("customer_id") != company.customer_id
                or company.pk != batch.project.company_id
                or company.customer_id != batch.project.customer_id
            ):
                continue
            request = getattr(batch, "billing_request", None)
            if request is not None and not billing_company_matches(
                request, company, company_facts=facts
            ):
                continue
            eligible.append(batch.pk)
    return eligible


def billing_application_candidates(actor, *, customer_id=None, search="", offset=0, limit=50):
    from .acceptance_read import AcceptanceReadProjection, acceptance_read_rows
    from .acceptances import _result

    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    projects = operation_rows(
        actor,
        visible_projects(actor, authorization=authorization),
        MANAGE,
        "pm_id",
        authorization=authorization,
    )
    rows = AcceptanceBatch.objects.filter(
        project__in=projects,
        status="ACCEPTED",
    ).exclude(pk__in=BillingApplicationMember.objects.filter(active=True).values("batch_id"))
    if customer_id is not None:
        rows = rows.filter(project__customer_id=customer_id)
    if search.strip():
        rows = rows.filter(
            Q(project__project_name__icontains=search.strip())
            | Q(acceptance_no__icontains=search.strip())
            | Q(project__customer__customer_name__icontains=search.strip())
        )
    # Filter completed history in SQL, and aggregate allocations once instead of
    # querying every accepted batch. Only remaining candidates need source validation.
    money = DecimalField(max_digits=18, decimal_places=2)
    rows = rows.annotate(
        candidate_target=Coalesce(
            "billing_request__current_target_amount",
            "billing_request__amount",
            "amount",
            output_field=money,
        ),
        candidate_invoiced=Coalesce(
            Sum(
                "invoice_allocations__amount",
                filter=Q(invoice_allocations__invoice__status="ISSUED"),
            ),
            Value(ZERO),
            output_field=money,
        ),
    ).filter(
        Q(candidate_target__gt=F("candidate_invoiced"))
        | (Q(candidate_target=0, candidate_invoiced=0) & ~Q(billing_request__status="COMPLETED"))
    )
    direct_facts = (
        ~Q(workflow_version=1)
        & Q(company_id__isnull=False)
        & (Q(billing_request__isnull=True) | Q(billing_request__company_id__isnull=False))
        & (
            Q(approval_group_member__isnull=True)
            | Q(approval_group_member__group__company_id__isnull=False)
        )
    )
    legacy_ids = _legacy_candidate_ids(rows.exclude(direct_facts))
    direct = rows.filter(direct_facts).filter(_direct_candidate_eligibility())
    eligible = rows.filter(Q(pk__in=direct.values("pk")) | Q(pk__in=legacy_ids))
    count = eligible.count()
    batches = list(
        acceptance_read_rows(eligible.order_by("pk")).select_related("company", "project__company")[
            offset : offset + limit
        ]
    )
    company_facts = CompanyReadFacts(batches)
    page = [
        (batch, batch.candidate_target - batch.candidate_invoiced, *company_facts.resolve(batch))
        for batch in batches
    ]
    projection = AcceptanceReadProjection([row[0] for row in page], authorization)
    return {
        "count": count,
        "items": [
            {
                **_result(actor, batch, projection=projection),
                "customer_id": batch.project.customer_id,
                "customer_name": batch.project.customer.customer_name,
                "company_id": company.pk,
                "company_snapshot": basic_company_display(frozen_company),
                **billing_company_values(company),
                "target_amount": remaining,
            }
            for batch, remaining, company, frozen_company in page
        ],
    }


def _event(actor, application, action, reason, key, digest, *, before=None):
    record_business_operation(
        actor=actor,
        action="billing_application." + action.lower(),
        object_type="billing_application",
        object_id=application.pk,
        before=before or {},
        after={"status": application.status, "version": application.version},
        reason=reason,
    )
    return BillingApplicationEvent.objects.create(
        application=application,
        actor=actor,
        action=action,
        reason=reason,
        idempotency_key=key,
        request_hash=digest,
        before=before or {},
        after={"status": application.status, "version": application.version},
    )


@transaction.atomic
def billing_application_create(actor, data):
    actor = _actor(actor)
    data = validated(BillingApplicationCreate, data)
    items = sorted(data["items"], key=lambda item: item["acceptance_id"])
    ids = [item["acceptance_id"] for item in items]
    if len(set(ids)) != len(ids):
        raise HttpError(422, "不可重复选择验收批次")
    digest = fingerprint({"items": items, "reason": data["reason"].strip()})
    lock_structure_mutation()
    pointers = list(AcceptanceBatch.objects.filter(pk__in=ids).values_list("pk", "project_id"))
    if len(pointers) != len(ids):
        raise Http404
    projects = {
        pk: project_for_actor(actor, pk, lock=True) for pk in sorted({p[1] for p in pointers})
    }
    if any(not operation_allowed(actor, project, MANAGE) for project in projects.values()):
        raise PermissionDenied
    lock_idempotency(actor, data["idempotency_key"], "billing-application")
    existing = BillingApplication.objects.filter(
        submitted_by=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if existing:
        if existing.request_hash != digest:
            raise HttpError(409, "请求键已用于其他申请内容")
        return application_out(actor, existing)
    if len({p.customer_id for p in projects.values()}) != 1:
        raise HttpError(409, "仅同一客户且购方一致的验收可合并申请")
    batches = list(AcceptanceBatch.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    customer = Customer.objects.select_for_update().get(
        pk=next(iter(projects.values())).customer_id
    )
    companies = {}
    for batch in batches:
        batch.project = projects[batch.project_id]
        subject = require_invoice_company(batch, batch.project)
        companies[subject.pk] = subject
    if len(companies) != 1:
        raise HttpError(409, "仅同一客户、同一公司主体的验收可合并申请")
    company = next(iter(companies.values()))
    frozen_company = company_snapshot(company)
    prepared = []
    for item, batch in zip(items, batches, strict=True):
        batch.project = projects[batch.project_id]
        if batch.status != "ACCEPTED" or batch.version != item["version"]:
            raise HttpError(409, "验收已更新，请刷新后重试")
        if batch.workflow_version == 1 and legacy_confirmation_source(batch) is None:
            raise HttpError(409, "历史验收确认依据不完整，请先核对原客户确认记录")
        if BillingApplicationMember.objects.filter(batch=batch, active=True).exists():
            raise HttpError(409, "验收已被其他申请占用")
        request = ensure_billing_snapshot(actor, batch)
        require_billing_company(request, expected_company=company)
        target, invoiced = current_target(request), _allocated(batch)
        if target < invoiced or (
            target == invoiced and (target > 0 or request.status == "COMPLETED")
        ):
            raise HttpError(409, "验收无可申请金额或仍有待调整发票")
        snapshot = {
            "version": batch.version,
            "project_id": batch.project_id,
            "project_code": request.project_code,
            "project_name": request.project_name,
            "acceptance_no": request.acceptance_no,
            "amount": str(request.amount),
            "current_target_amount": str(target),
            "prior_invoice_total": str(invoiced),
            "customer_name": customer.customer_name,
            "customer_id": customer.pk,
            "company_id": company.pk,
            "company_snapshot": frozen_company,
            "pm_name": request.pm_name,
            "payment_terms_days": company.payment_terms_days,
            "evidence_file_id": batch.evidence_file_id,
            "acceptance_file_id": batch.acceptance_file_id,
            **billing_company_values(company),
        }
        prepared.append((batch, request, target - invoiced, snapshot))
    total = sum((row[2] for row in prepared), ZERO)
    if total > 0 and (not company.full_name.strip() or not company.taxpayer_id.strip()):
        raise HttpError(409, "请先完善客户购方抬头和纳税人识别号，再提交开票申请")
    if total > Decimal("9999999999999999.99"):
        raise HttpError(422, "申请金额超出支持范围")
    application = BillingApplication.objects.create(
        customer=customer,
        company=company,
        company_snapshot=frozen_company,
        total_amount=total,
        submitted_by=actor,
        reason=data["reason"].strip(),
        idempotency_key=data["idempotency_key"],
        request_hash=digest,
    )
    for batch, request, remaining, snapshot in prepared:
        BillingApplicationMember.objects.create(
            application=application,
            batch=batch,
            billing_request=request,
            target_amount=remaining,
            snapshot=snapshot,
        )
    _event(
        actor, application, "SUBMITTED", application.reason, "submit:" + str(application.pk), digest
    )
    work = ProjectWorkItem.objects.create(
        project_id=min(projects),
        kind="BILLING_APPLICATION_FINANCE",
        source_key=f"billing-application:{application.pk}:finance",
        audience="FINANCE",
        title=f"开票申请 · {application.pk}",
        evidence=application_work_evidence(application),
    )
    application.finance_work_item = work
    application.save(update_fields=["finance_work_item"])
    _retire_legacy_work([batch.pk for batch in batches])
    return application_out(actor, application)


def _retire_legacy_work(batch_ids):
    from ..models import AcceptanceGroupHandoff

    request_ids = AcceptanceBillingRequest.objects.filter(batch_id__in=batch_ids).values_list(
        "pk", flat=True
    )
    keys = [f"billing-request:{pk}:finance" for pk in request_ids]
    handoffs = AcceptanceGroupHandoff.objects.filter(group__members__batch_id__in=batch_ids)
    ProjectWorkItem.objects.filter(
        Q(source_key__in=keys)
        | Q(pk__in=handoffs.values("finance_work_item_id"))
        | Q(pk__in=handoffs.values("exception_work_item_id"))
    ).filter(status="OPEN").update(status="RETIRED", completed_at=timezone.now())


def application_work_evidence(application):
    from .invoice_details import invoice_work_values

    invoice = application.invoices.filter(status="ISSUED").order_by("-pk").first()
    company, frozen_company = resolved_company_facts(application)
    return {
        "billing_application_id": application.pk,
        "company_id": company.pk if company else None,
        "company_snapshot": basic_company_display(frozen_company),
        "approval_group_id": None,
        "customer_id": application.customer_id,
        "total_amount": str(application.total_amount),
        "current_target_total_amount": str(application.total_amount),
        "member_count": application.members.count(),
        "members": [
            {
                **public_company_snapshots(member.snapshot),
                **invoice_work_values(invoice),
                "batch_id": member.batch_id,
                "billing_request_id": member.billing_request_id,
                "amount": str(member.target_amount),
                "current_target_amount": str(member.target_amount),
                "status": application.status,
            }
            for member in application_members(application)
        ],
    }


def sync_application_completion(application):
    invoice = application.invoices.filter(status="ISSUED").first()
    if invoice is None:
        return
    if application.status == "SUBMITTED":
        before = {"status": application.status, "version": application.version}
        application.status = "INVOICED"
        application.version += 1
        application.save(update_fields=["status", "version"])
        _event(
            invoice.actor,
            application,
            "INVOICED",
            "",
            f"invoice:{invoice.pk}",
            fingerprint({"invoice_id": invoice.pk}),
            before=before,
        )
        application.members.filter(active=True).update(active=False)
    ProjectWorkItem.objects.filter(pk=application.finance_work_item_id).update(
        status="DONE", completed_at=timezone.now(), evidence=application_work_evidence(application)
    )


def _release(actor, application, status, reason, key, digest):
    before = {"status": application.status, "version": application.version}
    application.status = status
    application.closed_reason = reason
    application.version += 1
    application.save(update_fields=["status", "closed_reason", "version"])
    application.members.filter(active=True).update(active=False)
    _event(actor, application, status, reason, key, digest, before=before)
    ProjectWorkItem.objects.filter(pk=application.finance_work_item_id).update(
        status="DONE" if status == "COMPLETED_ZERO" else "RETIRED",
        completed_at=timezone.now(),
        evidence=application_work_evidence(application),
    )


@transaction.atomic
def billing_application_action(actor, application_id, data, *, action):
    actor = _actor(actor)
    payload = validated(BillingApplicationAction, data)
    finance = action != "CANCELLED"
    if finance:
        require_finance_workspace(actor)
    application, members = lock_application(
        actor,
        application_id,
        operation="annotation.create_settlement_invoice" if finance else MANAGE,
    )
    require_application_access(actor, members, finance=finance)
    if finance:
        require_payload(
            actor,
            "invoice",
            {"reason": payload["reason"]},
            owners={m.batch.project.pm_id for m in members},
        )
    digest = fingerprint({"application_id": application_id, "action": action, **payload})
    lock_idempotency(actor, payload["idempotency_key"], "billing-application-action")
    existing = BillingApplicationEvent.objects.filter(
        actor=actor, idempotency_key=payload["idempotency_key"]
    ).first()
    if existing:
        if existing.request_hash != digest:
            raise HttpError(409, "请求键已用于其他处理内容")
        return application_out(actor, application, finance=finance)
    if (
        application.version != payload["version"]
        or application.status != "SUBMITTED"
        or application.invoices.exists()
    ):
        raise HttpError(409, "申请已更新或已有发票，不可退回或取消")
    if action == "COMPLETED_ZERO":
        from modules.iam.services import require_finance_fields

        from .acceptance_billing import _complete_zero_request

        validate_application_targets(application, members)
        if application.total_amount != 0:
            raise HttpError(409, "仅零金额申请可确认无需开票")
        for member in members:
            require_finance_fields(
                actor,
                "invoice",
                ("amount",),
                action="view",
                owner_person_id=member.batch.project.pm_id,
            )
            _complete_zero_request(
                actor,
                member.billing_request,
                project=member.batch.project,
                reason=payload["reason"],
            )
    _release(
        actor, application, action, payload["reason"].strip(), payload["idempotency_key"], digest
    )
    return application_out(actor, application, finance=finance)


def return_after_invoice_reversal(actor, application):
    if application.status != "INVOICED" or application.invoices.filter(status="ISSUED").exists():
        raise HttpError(409, "申请仍有生效发票，不可释放")
    _release(
        actor,
        application,
        "RETURNED",
        "发票已冲销，退回 PMO 重新安排",
        f"reverse:{application.pk}:{application.version}",
        fingerprint({"application": application.pk, "version": application.version}),
    )
