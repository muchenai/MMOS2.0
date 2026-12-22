import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, Subquery, Value
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.services import (
    active_person_id,
    application_scope_allows,
    business_has_permission,
    business_permissions_enabled,
    finance_field_access,
    project_has_permission,
    require_business_permission,
    require_finance_workspace,
    user_display_names,
)
from modules.organization.services import lock_structure_mutation

from ..customer_names import customer_name_key
from ..flow_revision import new_flow_revision
from ..models import (
    Customer,
    CustomerCompany,
    CustomerNumberSequence,
    ProjectInitiationRequest,
    ProjectRequirement,
)
from ..pricing import PricingMethod
from ..project_names import project_name_key
from ..project_status import TERMINAL_PROJECT_STATUSES
from ..schemas import (
    CustomerCreate,
    CustomerDeleteInput,
    CustomerInput,
    RequirementCreateInput,
    RequirementSubmit,
    RequirementUpdate,
)
from .access import (
    check_dates,
    check_url,
    manages_projects,
    require_pmo,
    search_projects,
    visible_projects,
)
from .customer_access import customer_allowed, require_customer_operation
from .customer_finance_sync import customer_sync_result, customer_sync_rows
from .finance_projection import finance_read, require_payload
from .project_read_authorization import ProjectReadAuthorization
from .requirement_lifecycle import (
    DEADLINE_REASON,
    deadline_reached,
    due_requirements,
    expire_locked,
    relistable,
)

REQUIREMENT_SUBMIT_STATES = frozenset({"ACTIVE", "DRAFT", "INCOMPLETE"})


def _audited_customer_write(function):
    @wraps(function)
    def wrapped(actor, *args, **kwargs):
        try:
            return function(actor, *args, **kwargs)
        except Exception as error:
            record_business_operation(
                actor=actor,
                action="customer.denied"
                if isinstance(error, PermissionDenied)
                else "customer.failed",
                object_type="customer",
                object_id=kwargs.get("customer_id")
                or (args[0] if args and isinstance(args[0], int) else 0),
                after={},
                reason=str(error) if isinstance(error, HttpError) else type(error).__name__,
            )
            raise

    return wrapped


def require_customer_admin(actor):
    require_customer_operation(actor, "edit_customer", require_view=True)


@finance_read("customer")
def customers(actor, *, search="", offset=0, limit=50):
    require_customer_operation(actor, "view_customers")
    access = finance_field_access(actor, "customer")
    term = search.strip()
    rows = Customer.objects.filter(source_alias__isnull=True)
    if term:
        query = Q(pk__in=[])
        for field in ("customer_code", "customer_name", "customer_full_name", "taxpayer_id"):
            if access[field]["read"] == "full":
                query |= Q(**{field + "__icontains": term})
        company_query = Q(pk__in=[])
        for company_field, canonical in (
            ("company_code", "customer_code"),
            ("short_name", "customer_name"),
            ("full_name", "customer_full_name"),
            ("taxpayer_id", "taxpayer_id"),
        ):
            if access[canonical]["read"] == "full":
                company_query |= Q(**{company_field + "__icontains": term})
        if company_query != Q(pk__in=[]):
            query |= Q(
                Exists(CustomerCompany.objects.filter(company_query, customer_id=OuterRef("pk")))
            )
        rows = rows.filter(query)
    return {
        "count": rows.count(),
        "items": [
            customer_sync_result(row)
            for row in customer_sync_rows(rows.order_by("customer_id"))[offset : offset + limit]
        ],
    }


def customer_summary(actor, *, search="", offset=0, limit=50):
    """PM/PMO read-only view: exactly three business fields, never billing data."""
    if not actor.is_active:
        raise PermissionDenied
    authorization = ProjectReadAuthorization(actor)
    rows = Customer.objects.only(
        "customer_id", "customer_code", "customer_name", "customer_full_name"
    ).filter(source_alias__isnull=True)
    # A project or acceptance permission is not a global customer-directory grant.
    # Reuse the established project scope before filtering, counting or pagination.
    customer_domain = any(
        authorization.scopes.get("annotation." + operation) == "all"
        for operation in (
            "view_customer_contacts",
            "manage_customer_contacts",
            "view_customer_visits",
            "manage_customer_visits",
            "manage_project_customers",
        )
    )
    if not (customer_allowed(actor, "view_customers") or customer_domain):
        projects = visible_projects(actor, authorization=authorization)
        rows = rows.filter(pk__in=projects.values("customer_id"))
    term = search.strip()
    if term:
        rows = rows.filter(
            Q(customer_code__icontains=term)
            | Q(customer_name__icontains=term)
            | Q(customer_full_name__icontains=term)
            | Q(
                Exists(
                    CustomerCompany.objects.filter(
                        Q(company_code__icontains=term)
                        | Q(short_name__icontains=term)
                        | Q(full_name__icontains=term),
                        customer_id=OuterRef("pk"),
                    )
                )
            )
        )
    return {
        "count": rows.count(),
        "items": [
            {
                "customer_id": row.customer_id,
                "customer_code": row.customer_code,
                "customer_name": row.customer_name,
                "customer_full_name": row.customer_full_name,
            }
            for row in rows.order_by("customer_id")[offset : offset + limit]
        ],
    }


@finance_read("customer")
def customer_detail(actor, customer_id):
    require_customer_operation(actor, "view_customers")
    return customer_sync_result(get_object_or_404(Customer, pk=customer_id))


@finance_read("customer", refresh=True)
@_audited_customer_write
@transaction.atomic
def save_customer(actor, data, *, customer_id=None):
    lock_structure_mutation()
    if customer_id is not None and "project_prefix" in data:
        raise HttpError(422, "项目编号前缀创建后不可修改")
    # A prefix is a creation-only identifier authorized by create_customer, never
    # a generally editable finance field. Update DTO still forbids it entirely.
    require_payload(
        actor, "customer", data, protocol=("project_prefix",) if customer_id is None else ()
    )
    supplied_fields = set(data)
    legacy_finance = {
        "customer_full_name",
        "taxpayer_id",
        "invoice_project_name",
        "tax_classification_code",
        "payment_terms_days",
    }
    if "status" in supplied_fields:
        raise HttpError(422, "客户层仅维护统一名称和签单策略，停用请在公司主体中办理")
    if supplied_fields & legacy_finance:
        raise HttpError(422, "公司全称、税号及开票资料请在公司主体中维护")
    if customer_id is None:
        require_customer_operation(actor, "create_customer")
        if data.get("status", "ACTIVE") != "ACTIVE":
            require_customer_operation(actor, "set_customer_status")
    else:
        require_customer_operation(actor, "view_customers")
        if "status" in supplied_fields:
            require_customer_operation(actor, "set_customer_status", require_view=True)
        if supplied_fields - {"status", "version"}:
            require_customer_operation(actor, "edit_customer", require_view=True)
        if not supplied_fields - {"version"}:
            raise HttpError(422, "请提供需要修改的客户字段")
    data = validated(CustomerInput if customer_id is not None else CustomerCreate, data)
    if "customer_name" in supplied_fields and data["customer_name"] is None:
        raise HttpError(422, "客户名称不能为空")
    if "status" in supplied_fields and data["status"] is None:
        raise HttpError(422, "客户状态不能为空")
    from ..models.customer_finance_sync import CustomerMutation

    request_key = data.pop("idempotency_key", None)
    payload_hash = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    if request_key:
        previous = CustomerMutation.objects.filter(actor=actor, key=request_key).first()
        if previous:
            if previous.payload_hash != payload_hash:
                raise HttpError(409, "幂等键已用于其他客户资料")
            existing = Customer.objects.filter(pk=previous.customer_id).first()
            if existing is None:
                raise HttpError(409, "该创建操作对应客户已删除")
            record_business_operation(
                actor=actor,
                action="customer.create_replayed",
                object_type="customer",
                object_id=existing.pk,
                after={},
            )
            if not customer_allowed(actor, "view_customers"):
                # A create-only retry is a receipt for this request, not a way to
                # read later financial edits made by another customer maintainer.
                for field, value in data.items():
                    setattr(existing, field, value)
                existing.version = 1
                existing.sync_status, existing.sync_error = "COMPLETE", ""
                return existing
            return customer_sync_result(existing)
    if customer_id is not None:
        # Older clients only maintain the name/status. Omission must not erase financial data.
        for field in (
            "customer_name",
            "status",
            "customer_full_name",
            "taxpayer_id",
            "invoice_project_name",
            "tax_classification_code",
            "payment_terms_days",
        ):
            if field not in supplied_fields:
                data.pop(field)
    if customer_id is not None and data["requires_quotation_signing"] is None:
        del data["requires_quotation_signing"]
    row = (
        get_object_or_404(Customer.objects.select_for_update(), pk=customer_id)
        if customer_id is not None
        else None
    )
    if row is not None and row.status == "INACTIVE" and data.get("status") == "ACTIVE":
        raise HttpError(409, "已停用客户不能重新启用")
    if row is not None and all(
        getattr(row, field) == value for field, value in data.items() if field != "version"
    ):
        record_business_operation(
            actor=actor,
            action="customer.disable_replayed"
            if row.status == "INACTIVE" and data.get("status") == "INACTIVE"
            else "customer.unchanged",
            object_type="customer",
            object_id=row.pk,
            after={"status": row.status},
        )
        return customer_sync_result(row)
    if row is not None and row.version != data["version"]:
        raise HttpError(409, "客户资料已被其他操作更新，请重新读取后再保存")
    names = Customer.objects.alias(name_key=customer_name_key("customer_name")).filter(
        name_key=customer_name_key(
            Value(data.get("customer_name", row.customer_name if row else ""))
        )
    )
    if row:
        names = names.exclude(pk=row.pk)
    if names.exists():
        raise HttpError(409, "客户名称已存在，请使用其他名称")
    if (
        row is None
        and Customer.objects.filter(project_prefix__iexact=data["project_prefix"]).exists()
    ):
        raise HttpError(409, "项目编号前缀已被使用")
    before = {k: getattr(row, k) for k in data if k != "version"} if row else {}
    try:
        with transaction.atomic():
            if row:
                for key, value in data.items():
                    if key == "version":
                        continue
                    setattr(row, key, value)
                row.version += 1
                row.save()
            else:
                sequence, _ = CustomerNumberSequence.objects.get_or_create(key="customer")
                sequence = CustomerNumberSequence.objects.select_for_update().get(pk=sequence.pk)
                if "customer_code" not in data:
                    while True:
                        sequence.customer_code_value += 1
                        code = f"KH{sequence.customer_code_value:06d}"
                        if not Customer.objects.filter(customer_code=code).exists():
                            data["customer_code"] = code
                            break
                sequence.save(update_fields=["customer_code_value"])
                data.pop("version", None)
                row = Customer.objects.create(**data)
    except IntegrityError as exc:
        if (
            getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            == "customer_name_normalized_uq"
        ):
            raise HttpError(409, "客户名称已存在，请使用其他名称") from None
        raise HttpError(409, "客户编码或项目编号前缀重复") from None
    record_business_operation(
        actor=actor,
        action="customer.updated" if before else "customer.created",
        object_type="customer",
        object_id=row.pk,
        before=before,
        after={k: v for k, v in data.items() if k != "version"},
    )
    if request_key:
        CustomerMutation.objects.create(
            actor=actor, key=request_key, payload_hash=payload_hash, customer_id=row.pk
        )
    return customer_sync_result(row)


def _recalculate_open_receivable_dates(actor, customer, *, receivable_id=None):
    """Recalculate unpaid invoice dates inside the customer-save transaction."""
    from ..models.settlement import ReceiptAllocation, SettlementReceivable

    paid_lines = ReceiptAllocation.objects.filter(status="POSTED", receipt__status="POSTED")
    rows = (
        SettlementReceivable.objects.filter(
            Q(invoice_allocation__invoice__group__customer=customer)
            | Q(invoice_allocation__invoice__group__isnull=True, project__customer=customer),
            invoice_allocation__invoice__status="ISSUED",
            invoice_allocation__invoice__company__isnull=True,
        )
        .select_for_update(of=("self",))
        .select_related("invoice_allocation__invoice")
        .prefetch_related(
            Prefetch("receipt_allocations", queryset=paid_lines, to_attr="paid_lines")
        )
        .order_by("pk")
    )
    if receivable_id is not None:
        rows = rows.filter(pk=receivable_id)
    changed = []
    for row in rows:
        paid = sum((line.amount for line in row.paid_lines), Decimal("0.00"))
        if paid >= row.amount:
            continue
        try:
            due = (
                row.invoice_allocation.invoice.issued_on
                + timedelta(days=customer.payment_terms_days)
                if customer.payment_terms_days is not None
                else None
            )
        except OverflowError:
            raise HttpError(422, "账期导致预计回款日期超出可用范围") from None
        if row.due_date != due:
            record_business_operation(
                actor=actor,
                action="settlement.receivable_due_date_recalculated",
                object_type="settlement_receivable",
                object_id=row.pk,
                before={"due_date": row.due_date},
                after={"due_date": due},
            )
            row.due_date = due
            changed.append(row)
    if changed:
        SettlementReceivable.objects.bulk_update(changed, ["due_date"])


def sync_pending_billing_customer(customer):
    """Push edited billing details to invoices that finance has not confirmed yet.

    Confirmed invoices keep the buyer name, tax id, invoice project name and tax code that
    were valid when they were issued, so a later customer edit can never rewrite history.
    """
    from ..models import AcceptanceGroupHandoff, ProjectWorkItem
    from ..models.billing_requests import AcceptanceBillingRequest
    from .acceptance_billing import sync_single_billing_work
    from .acceptance_group_handoff import group_work_evidence

    pending = AcceptanceBillingRequest.objects.filter(
        customer_id=customer.pk, company__isnull=True, status="PENDING"
    )
    updated = pending.update(
        customer_full_name=customer.customer_full_name,
        taxpayer_id=customer.taxpayer_id,
        invoice_project_name=customer.invoice_project_name,
        tax_classification_code=customer.tax_classification_code,
    )
    # Work items contain a projection used directly by the finance list. Refresh it in
    # the same transaction, while leaving the original acceptance customer name intact.
    handoffs = (
        AcceptanceGroupHandoff.objects.filter(
            group__customer=customer,
            finance_work_item__isnull=False,
            group__members__batch__billing_request__status="PENDING",
        )
        .select_related("group")
        .distinct()
    )
    for handoff in handoffs:
        ProjectWorkItem.objects.filter(pk=handoff.finance_work_item_id).update(
            evidence=group_work_evidence(handoff.group)
        )
    for request in pending.select_related("customer"):
        sync_single_billing_work(request)
    return updated


@_audited_customer_write
@transaction.atomic
def delete_customer(actor, customer_id, *, version):
    lock_structure_mutation()
    require_finance_workspace(actor)
    require_customer_operation(actor, "delete_customer", require_view=True)
    expected_version = validated(CustomerDeleteInput, {"version": version})["version"]
    from modules.audit.models import BusinessOperation

    from ..models.customer_finance_sync import CustomerFinanceSync

    row = Customer.objects.select_for_update().filter(pk=customer_id).first()
    if row is None:
        if BusinessOperation.objects.filter(
            action="customer.deleted", object_type="customer", object_id=str(customer_id)
        ).exists():
            record_business_operation(
                actor=actor,
                action="customer.delete_replayed",
                object_type="customer",
                object_id=customer_id,
                after={"deleted": True},
            )
            return {"customer_id": customer_id, "deleted": True}
        get_object_or_404(Customer, pk=customer_id)
    if row.version != expected_version:
        raise HttpError(409, "客户资料已更新，请重新读取后删除")
    if row.contacts.exists():
        raise HttpError(409, "客户存在关联联系人，不能删除")
    conflict = (
        "客户已被联系人、公司主体、需求、项目、立项申请或财务记录引用，不能删除；"
        "请先核对并处理关联记录"
    )
    # Include historical/withdrawn applications: these snapshots remain business evidence.
    references = Q()
    for path in (
        "snapshot__customer_id",
        "details__customer_id",
        "details__quotation_customer_id",
        "inheritance_snapshot__customer_id",
        "inheritance_snapshot__snapshot__customer_id",
    ):
        references |= Q(**{f"{path}__in": [row.pk, str(row.pk)]})
    if ProjectInitiationRequest.objects.filter(references).exists():
        raise HttpError(409, conflict)
    # Check every reverse FK, including financial records, without cascading any data.
    for relation in Customer._meta.related_objects:
        if relation.related_model is CustomerFinanceSync:
            continue
        if relation.related_model._base_manager.filter(**{relation.field.attname: row.pk}).exists():
            raise HttpError(409, conflict)
    before = {
        key: getattr(row, key)
        for key in (
            "customer_code",
            "customer_name",
            "project_prefix",
            "status",
            "requires_quotation_signing",
        )
    }
    try:
        with transaction.atomic():
            row.delete()
    except ProtectedError:
        raise HttpError(409, conflict) from None
    record_business_operation(
        actor=actor,
        action="customer.deleted",
        object_type="customer",
        object_id=customer_id,
        before=before,
        after={},
    )
    return {"customer_id": customer_id, "deleted": True}


def _visible_requirements(actor, *, authorization):
    granular = authorization.granular
    permitted = authorization.has_permission
    is_pmo = (
        permitted(actor, "annotation.view_all_requirements")
        if granular
        else permitted(actor, "annotation.manage_all_projects")
    )
    allowed = (
        permitted(actor, "annotation.view_available_requirements")
        if granular
        else permitted(actor, "annotation.view_project") and authorization.person_id
    )
    if not actor.is_active or not (is_pmo or allowed):
        raise PermissionDenied
    rows = ProjectRequirement.objects.select_related("customer").filter(is_legacy=False)
    if not is_pmo:
        available = Q(status="AVAILABLE") & ~due_requirements()
        # Choose the current claim before applying its owner's permission scope.
        # A withdrawn historical application must never grant access to a later claim.
        current = ProjectInitiationRequest.objects.filter(
            Q(status__in=("EDITING", "RETURNED", "SUBMITTED", "APPROVED"))
            | Q(status="WITHDRAWN", initiation_source__gt=""),
            requirement_id=OuterRef("pk"),
        ).order_by("-id")
        rows = rows.alias(_claim_pm=Subquery(current.values("responsible_pm_id")[:1]))
        claimed = Q(status__in=("CLAIMING", "CLAIMED"), _claim_pm__isnull=False)
        if granular:
            own_ok = authorization.person_id is not None and application_scope_allows(
                authorization.application_context,
                "annotation.view_application",
                owner_person_id=authorization.person_id,
                assigned=False,
            )
            other_ok = application_scope_allows(
                authorization.application_context,
                "annotation.view_application",
                owner_person_id=None,
                assigned=False,
            )
            if own_ok and other_ok:
                pass
            elif own_ok:
                claimed &= Q(_claim_pm=authorization.person_id)
            elif other_ok:
                if authorization.person_id is not None:
                    claimed &= ~Q(_claim_pm=authorization.person_id)
            else:
                claimed &= Q(pk__in=[])
        else:
            scope = authorization.scopes.get("annotation.view_project", "none")
            if scope == "self":
                claimed &= (
                    Q(_claim_pm=authorization.person_id)
                    if authorization.person_id
                    else Q(pk__in=[])
                )
            elif scope == "all_except_self":
                if authorization.person_id:
                    claimed &= ~Q(_claim_pm=authorization.person_id)
            elif scope != "all":
                claimed &= Q(pk__in=[])
        rows = rows.filter(available | claimed)
    return rows


def requirements(actor, *, search="", offset=0, limit=50, status=None, customer_id=None):
    authorization = ProjectReadAuthorization(actor)
    rows = _visible_requirements(actor, authorization=authorization).filter(
        Q(name__icontains=search) | Q(requirement_code__icontains=search)
    )
    if customer_id is not None:
        rows = rows.filter(customer_id=customer_id)
    if status == "DRAFT":
        rows = rows.filter(status__in=("ACTIVE", "DRAFT"))
    elif status == "OFFLINE":
        rows = rows.filter(Q(status="OFFLINE") | due_requirements())
    elif status == "AVAILABLE":
        rows = rows.filter(status=status).exclude(due_requirements())
    elif status is not None:
        rows = rows.filter(status=status)
    return {
        "count": rows.count(),
        "items": [
            requirement_result(actor, row, authorization=authorization, include_files=False)
            for row in rows.order_by("-id")[offset : offset + limit]
        ],
    }


def requirement_customer_options(actor, *, search="", offset=0, limit=20, customer_id=None):
    authorization = ProjectReadAuthorization(actor)
    visible = _visible_requirements(actor, authorization=authorization)
    # Choices follow requirement visibility, including inactive linked customers.
    rows = Customer.objects.filter(pk__in=visible.values("customer_id")).filter(
        Q(customer_name__icontains=search) | Q(customer_code__icontains=search)
    )
    if customer_id is not None:
        rows = rows.filter(pk=customer_id)
    return {
        "count": rows.count(),
        "items": [
            {"id": row.pk, "label": f"{row.customer_name} · {row.customer_code}"}
            for row in rows.only("customer_name", "customer_code").order_by("customer_name", "pk")[
                offset : offset + limit
            ]
        ],
    }


def requirement_result(actor, row, *, authorization=None, include_files=True):
    # Mutation callers reach this only after their checks and writes. Build a new
    # read snapshot here, never reuse the authorization from before the mutation.
    authorization = authorization or ProjectReadAuthorization(actor)
    granular = authorization.granular
    permitted = authorization.has_permission
    full = (
        permitted(actor, "annotation.view_all_requirements")
        if granular
        else manages_projects(actor, authorization=authorization)
    )
    # Read projection only: never mutate persisted data on GET. The worker saves
    # the transition, while both reads and claim writes already enforce the deadline.
    if row.status == "AVAILABLE" and deadline_reached(row):
        row.status = "OFFLINE"
        row.unpublish_source = "DEADLINE"
        row.unpublish_reason = DEADLINE_REASON
    row.can_edit = full and (permitted(actor, "annotation.edit_requirement") if granular else True)
    row.can_unpublish = row.can_edit and row.status == "AVAILABLE"
    row.can_relist = (
        full
        and (permitted(actor, "annotation.submit_requirement") if granular else True)
        and relistable(row)
    )
    row.can_submit = (
        row.status in REQUIREMENT_SUBMIT_STATES
        and full
        and (permitted(actor, "annotation.submit_requirement") if granular else True)
    )
    person_id = authorization.person_id
    row.can_claim = (
        row.status == "AVAILABLE"
        and row.customer_id is not None
        and bool(person_id)
        and (
            permitted(actor, "annotation.claim_requirement", owner_person_id=person_id)
            and permitted(actor, "annotation.view_application", owner_person_id=person_id)
            and (full or permitted(actor, "annotation.view_available_requirements"))
            if granular
            else permitted(actor, "annotation.view_project", owner_person_id=person_id)
        )
    )
    if not full:
        row.source_text = ""
    elif include_files:
        from .requirement_attachments import requirement_files

        row.attachments = requirement_files(row.pk)
        row.attachment_count = len(row.attachments)
    return row


def visible_available_requirements(actor, *, search="", authorization=None):
    granular = authorization.granular if authorization else business_permissions_enabled()
    permitted = authorization.has_permission if authorization else business_has_permission
    project_permitted = authorization.has_permission if authorization else project_has_permission
    if not actor.is_active or not (
        any(
            permitted(actor, "annotation." + op)
            for op in ("view_available_requirements", "view_all_requirements")
        )
        if granular
        else (
            project_permitted(actor, "annotation.view_project")
            or manages_projects(actor, authorization=authorization)
        )
        and (authorization.person_id if authorization else active_person_id(actor))
    ):
        raise PermissionDenied
    search = search.strip()
    return (
        ProjectRequirement.objects.filter(
            is_legacy=False,
            status="AVAILABLE",
        )
        .exclude(due_requirements())
        .filter(
            Q(name__icontains=search)
            | Q(requirement_code__icontains=search)
            | Q(customer__customer_name__icontains=search)
        )
        .select_related("customer")
    )


def available_requirements(actor, *, search="", offset=0, limit=50):
    authorization = ProjectReadAuthorization(actor)
    rows = visible_available_requirements(actor, search=search, authorization=authorization)
    return {
        "count": rows.count(),
        "items": [
            requirement_result(actor, row, authorization=authorization, include_files=False)
            for row in rows.order_by("id")[offset : offset + limit]
        ],
    }


def _requirement_detail_result(actor, row, *, authorization):
    row = requirement_result(actor, row, authorization=authorization)
    row.claim = None
    permission = (
        "annotation.view_application" if authorization.granular else "annotation.view_project"
    )
    if row.status not in {"CLAIMING", "CLAIMED"} or not authorization.has_permission(
        actor, permission
    ):
        return row
    application = (
        ProjectInitiationRequest.objects.filter(
            Q(status__in=("EDITING", "RETURNED", "SUBMITTED", "APPROVED")),
            requirement_id=row.pk,
        )
        .only("id", "actor_id", "responsible_pm_id", "created_at", "status")
        .order_by("-id")
        .first()
    )
    if (
        application
        and application.actor_id
        and application.responsible_pm_id
        and authorization.has_permission(
            actor, permission, owner_person_id=application.responsible_pm_id
        )
    ):
        names = user_display_names([application.actor_id])
        row.claim = {
            "application_id": application.pk,
            "claimant_name": names[application.actor_id],
            "claimed_at": application.created_at,
            "application_status": application.status,
        }
    return row


def requirement_detail(actor, requirement_id):
    authorization = ProjectReadAuthorization(actor)
    row = get_object_or_404(
        _visible_requirements(actor, authorization=authorization),
        pk=requirement_id,
    )
    return _requirement_detail_result(actor, row, authorization=authorization)


@transaction.atomic
def submit_requirement(actor, requirement_id, data):
    lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(actor, "annotation.view_all_requirements")
        require_business_permission(actor, "annotation.submit_requirement")
    else:
        require_pmo(actor)
    row = get_object_or_404(
        ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
    )
    payload = validated(RequirementSubmit, data)
    if row.version != payload["version"]:
        raise HttpError(409, "需求已更新，请刷新后重试")
    # Compatibility for older clients; new creation already completes validation.
    if row.status == "AVAILABLE" and not deadline_reached(row):
        return requirement_result(actor, row)
    if row.status not in REQUIREMENT_SUBMIT_STATES:
        raise HttpError(409, "当前需求不可提交")
    if deadline_reached(row):
        raise HttpError(409, "需求截止时间已到，请调整截止时间后再提交")
    required = {
        "name": row.name.strip(),
        "business_type": row.business_type.strip(),
        "pricing_method": not row.pricing_method or row.pricing_method in PricingMethod,
        "customer_id": row.customer_id,
    }
    missing = [key for key, value in required.items() if not value]
    row.status = "INCOMPLETE" if missing else "AVAILABLE"
    row.version += 1
    row.save(update_fields=["status", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="requirement.submitted",
        object_type="requirement",
        object_id=row.pk,
        after={"status": row.status, "missing_fields": missing, "version": row.version},
    )
    return requirement_result(actor, row)


@transaction.atomic
def save_requirement(actor, data, *, requirement_id=None):
    lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(
            actor,
            "annotation.edit_requirement" if requirement_id else "annotation.create_requirement",
        )
        if requirement_id:
            require_business_permission(actor, "annotation.view_all_requirements")
    else:
        require_pmo(actor)
    data = validated(RequirementUpdate if requirement_id else RequirementCreateInput, data)
    creation_token = None
    creation_fingerprint = ""
    if not requirement_id:
        key = data.pop("idempotency_key")
        if key:
            creation_token = f"{actor.pk}:{key}"
            creation_fingerprint = hashlib.sha256(
                json.dumps(data, sort_keys=True, cls=DjangoJSONEncoder, ensure_ascii=False).encode()
            ).hexdigest()
            existing = ProjectRequirement.objects.filter(creation_token=creation_token).first()
            if existing:
                if existing.creation_fingerprint != creation_fingerprint:
                    raise HttpError(409, "同一请求标识不能用于不同需求")
                return requirement_result(actor, existing)
    file_ids = data.pop("append_attachment_file_ids" if requirement_id else "attachment_file_ids")
    images = data.pop("ocr_source_file_ids", [])
    receipt = data.pop("ocr_receipt", "")
    if requirement_id and file_ids:
        current = get_object_or_404(
            ProjectRequirement.objects.select_for_update(), pk=requirement_id
        )
        if current.status not in {"DRAFT", "INCOMPLETE", "AVAILABLE", "OFFLINE"}:
            raise HttpError(409, "当前状态不能补充需求附件")
    row = _persist_requirement(
        actor,
        data,
        requirement_id=requirement_id,
        creation_token=creation_token,
        creation_fingerprint=creation_fingerprint,
    )
    if file_ids or images or receipt:
        from .requirement_attachments import bind_requirement_files

        bind_requirement_files(
            actor,
            row,
            file_ids,
            supplement=bool(requirement_id),
            ocr_source_file_ids=images,
            ocr_receipt=receipt,
        )
    return requirement_result(actor, row)


def _persist_requirement(
    actor, data, *, requirement_id=None, creation_token=None, creation_fingerprint="", claimed=False
):
    """Persist validated fields within the owning intake or application transaction."""
    if (
        not requirement_id
        and data["expires_at"] is not None
        and data["expires_at"] <= timezone.now()
    ):
        raise HttpError(422, "需求截止时间必须晚于当前时间")
    duplicate_names = ProjectRequirement.objects.alias(name_key=project_name_key("name")).filter(
        name_key=project_name_key(Value(data["name"]))
    )
    if requirement_id is not None:
        duplicate_names = duplicate_names.exclude(pk=requirement_id)
    if duplicate_names.exists():
        raise HttpError(409, "需求名称已存在，请使用其他名称")
    check_dates(data["resource_start_date"], data["resource_end_date"])
    check_url(data["rule_document_url"])
    from .company_history import require_current_customer

    require_current_customer(data["customer_id"])
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=data["customer_id"])
    if requirement_id is None and customer.status != "ACTIVE":
        raise HttpError(422, "客户已停用，请重新选择")
    if not customer.project_prefix:
        raise HttpError(409, "客户须已配置项目编号前缀")
    before = {}
    if requirement_id:
        row = get_object_or_404(
            ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
        )
        version = data.pop("version")
        if row.version != version:
            raise HttpError(409, "需求已更新，请刷新后重试")
        if (
            row.status in {"AVAILABLE", "CLAIMING", "CLAIMED"}
            and data["pricing_method"]
            and data["pricing_method"] not in PricingMethod
        ):
            raise HttpError(422, "请选择有效的计价方式或留空")
        if row.customer_id != data["customer_id"]:
            raise HttpError(422, "需求客户创建后不可修改")
        proposed_code = data.pop("requirement_code")
        if proposed_code is not None and proposed_code != row.requirement_code:
            raise HttpError(422, "需求 ID 创建后不可修改")
        source_text = data.pop("source_text")
        if source_text is not None and source_text != row.source_text:
            raise HttpError(422, "原始需求文字创建后不可修改")
        # Settle the old deadline before replacing it. Otherwise an edit during
        # Beat's interval could implicitly reopen an already expired requirement.
        expire_locked(row)
        before = {key: getattr(row, key) for key in data}
        before["version"] = row.version
        before["status"] = row.status
        for key, value in data.items():
            setattr(row, key, value)
        if row.status in {"DRAFT", "INCOMPLETE", "ACTIVE"}:
            if deadline_reached(row):
                raise HttpError(422, "需求截止时间必须晚于当前时间")
            row.status = "AVAILABLE"
        row.version += 1
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError as error:
            if (
                getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
                == "requirement_name_normalized_uq"
            ):
                raise HttpError(409, "需求名称已存在，请使用其他名称") from None
            raise
    else:
        supplied_code = data.pop("requirement_code")
        try:
            with transaction.atomic():
                row = ProjectRequirement.objects.create(
                    **data,
                    requirement_code=supplied_code,
                    status="CLAIMING" if claimed else "AVAILABLE",
                    creation_token=creation_token,
                    creation_fingerprint=creation_fingerprint,
                    flow_revision=new_flow_revision(),
                    is_legacy=False,
                )
                if supplied_code is None:
                    generated_code = f"REQ-{row.pk:08d}"
                    suffix = 2
                    while (
                        ProjectRequirement.objects.filter(requirement_code=generated_code)
                        .exclude(pk=row.pk)
                        .exists()
                    ):
                        generated_code = f"REQ-{row.pk:08d}-{suffix}"
                        suffix += 1
                    row.requirement_code = generated_code
                    row.save(update_fields=["requirement_code"])
        except IntegrityError as error:
            if (
                getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
                == "requirement_name_normalized_uq"
            ):
                raise HttpError(409, "需求名称已存在，请使用其他名称") from None
            raise HttpError(409, "需求 ID 已存在") from None
    record_business_operation(
        actor=actor,
        action="requirement.updated" if before else "requirement.created",
        object_type="requirement",
        object_id=row.pk,
        before=before,
        after={key: value for key, value in data.items() if key != "source_text"}
        | {"version": row.version, "status": row.status}
        | ({"requirement_code": row.requirement_code} if not requirement_id else {}),
    )
    expire_locked(row)
    return row


def options(actor, kind, *, search="", offset=0, limit=50):
    authorization = ProjectReadAuthorization(actor)
    permitted = authorization.has_permission
    if authorization.granular:
        actions = {
            "customers": (
                "create_requirement",
                "edit_requirement",
                "claim_requirement",
                "edit_application",
            ),
            "people": ("reassign_project",),
            "parents": ("edit_project_basics",),
        }
        if not any(
            permitted(actor, "annotation." + op)
            for op in actions.get(kind, ("edit_project_basics",))
        ):
            raise PermissionDenied
    elif kind == "customers":
        if not actor.is_active or not (
            permitted(actor, "annotation.manage_all_projects")
            or (authorization.person_id and permitted(actor, "annotation.view_project"))
        ):
            raise PermissionDenied
    else:
        if not authorization.manager:
            raise PermissionDenied
    if kind == "people":
        from modules.hr.services import current_employee_q

        # 与 hr 同一在职口径：已审批离职（employment_status=LEFT）的人员不可再被选中。
        query = (
            Person.objects.filter(current_employee_q())
            .exclude(employee_no__isnull=True)
            .exclude(employee_no="")
        )
        query = query.filter(Q(name__icontains=search) | Q(employee_no__icontains=search)).order_by(
            "person_id"
        )
        label = lambda row: f"{row.employee_no} · {row.name}"  # noqa: E731
    elif kind == "customers":
        query = Customer.objects.filter(
            source_alias__isnull=True, project_prefix__isnull=False, customer_name__icontains=search
        ).order_by("customer_id")
        label = lambda row: f"{row.customer_code} · {row.customer_name}"  # noqa: E731
    else:
        query = search_projects(
            visible_projects(actor, authorization=authorization)
            .filter(parent__isnull=True)
            .exclude(status__in=TERMINAL_PROJECT_STATUSES),
            search,
        ).order_by("project_id")
        label = lambda row: f"{row.project_code} · {row.project_name}"  # noqa: E731
    return {
        "count": query.count(),
        "items": [{"id": row.pk, "label": label(row)} for row in query[offset : offset + limit]],
    }
