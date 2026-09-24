from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.services import active_person_id

from ..models import Customer, CustomerNumberSequence, ProjectRequirement
from ..project_status import TERMINAL_PROJECT_STATUSES
from ..schemas import (
    CustomerCreate,
    CustomerInput,
    RequirementInput,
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


def require_customer_admin(actor):
    if not actor.is_active or not actor.has_perm("annotation.manage_customers"):
        raise PermissionDenied


def customers(actor, *, search="", offset=0, limit=50):
    require_customer_admin(actor)
    rows = Customer.objects.filter(
        Q(customer_code__icontains=search) | Q(customer_name__icontains=search)
    )
    return {
        "count": rows.count(),
        "items": list(rows.order_by("customer_id")[offset : offset + limit]),
    }


def _next_customer_identifier(sequence, field_name, render, column, limit):
    while True:
        number = getattr(sequence, field_name) + 1
        setattr(sequence, field_name, number)
        candidate = render(number)
        if len(candidate) > limit:
            raise HttpError(409, "客户编号已用尽")
        if not Customer.objects.filter(**{column: candidate}).exists():
            return candidate


def allocate_customer_identifiers(*, need_code, need_prefix):
    # One locked row keeps concurrent creates from issuing the same number.
    sequence, _ = CustomerNumberSequence.objects.get_or_create(pk=1)
    sequence = CustomerNumberSequence.objects.select_for_update().get(pk=sequence.pk)
    code = (
        _next_customer_identifier(
            sequence, "code_value", lambda number: f"KH{number:06d}", "customer_code", 64
        )
        if need_code
        else None
    )
    prefix = (
        _next_customer_identifier(
            sequence, "prefix_value", lambda number: f"C{number:04d}", "project_prefix", 16
        )
        if need_prefix
        else None
    )
    sequence.save(update_fields=["code_value", "prefix_value"])
    return code, prefix


@transaction.atomic
def save_customer(actor, data, *, customer_id=None):
    require_customer_admin(actor)
    creating = customer_id is None
    data = validated(CustomerCreate if creating else CustomerInput, data)
    row = (
        None
        if creating
        else get_object_or_404(Customer.objects.select_for_update(), pk=customer_id)
    )
    before = {key: getattr(row, key) for key in data} if row else {}
    supplied_code = data.get("customer_code")
    supplied_prefix = data.get("project_prefix")
    generated = creating and not (supplied_code and supplied_prefix)
    for _ in range(8 if generated else 1):
        attempt = dict(data)
        if generated:
            # A manual insert can claim a number after the check. Keep the counter
            # outside this savepoint so the retry moves to the next number.
            code, prefix = allocate_customer_identifiers(
                need_code=not supplied_code, need_prefix=not supplied_prefix
            )
            if not supplied_code:
                attempt["customer_code"] = code
            if not supplied_prefix:
                attempt["project_prefix"] = prefix
        try:
            with transaction.atomic():
                if row:
                    for key, value in attempt.items():
                        setattr(row, key, value)
                    row.save()
                else:
                    row = Customer.objects.create(**attempt)
            break
        except IntegrityError:
            if not generated:
                raise HttpError(409, "客户编码或项目编号前缀重复") from None
    else:
        raise HttpError(409, "客户编码或项目编号前缀重复")
    record_business_operation(
        actor=actor,
        action="customer.updated" if before else "customer.created",
        object_type="customer",
        object_id=row.pk,
        before=before,
        after={
            "customer_code": row.customer_code,
            "customer_name": row.customer_name,
            "project_prefix": row.project_prefix,
            "status": row.status,
        },
    )
    return row


def _requirement_rows(*, search="", status=""):
    rows = ProjectRequirement.objects.filter(is_legacy=False).select_related("customer")
    if status:
        rows = rows.filter(status=status)
    if search:
        matched = Q(name__icontains=search) | Q(customer__customer_name__icontains=search)
        if search.isdigit() and len(search) <= 18:
            matched |= Q(pk=int(search))
        rows = rows.filter(matched)
    return rows


def requirements(actor, *, search="", offset=0, limit=50, status=""):
    require_pmo(actor)
    rows = _requirement_rows(search=search, status=status)
    return {"count": rows.count(), "items": list(rows.order_by("-id")[offset : offset + limit])}


def available_requirements(actor, *, search="", offset=0, limit=50):
    # PMO can review the pool without a person link. Claiming still requires one.
    if not actor.is_active or not (
        manages_projects(actor)
        or (actor.has_perm("annotation.view_project") and active_person_id(actor))
    ):
        raise PermissionDenied
    rows = _requirement_rows(search=search, status="AVAILABLE").filter(customer__status="ACTIVE")
    return {"count": rows.count(), "items": list(rows.order_by("-id")[offset : offset + limit])}


def requirement_detail(actor, requirement_id):
    require_pmo(actor)
    return get_object_or_404(
        ProjectRequirement.objects.select_related("customer"),
        pk=requirement_id,
        is_legacy=False,
    )


@transaction.atomic
def submit_requirement(actor, requirement_id, data):
    require_pmo(actor)
    row = get_object_or_404(
        ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
    )
    payload = validated(RequirementSubmit, data)
    if row.version != payload["version"]:
        raise HttpError(409, "需求已更新，请刷新后重试")
    required = {
        "name": row.name.strip(),
        "business_type": row.business_type.strip(),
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
    return row


@transaction.atomic
def save_requirement(actor, data, *, requirement_id=None):
    require_pmo(actor)
    data = validated(RequirementUpdate if requirement_id else RequirementInput, data)
    source_text = data.pop("source_text", "")
    check_dates(data["resource_start_date"], data["resource_end_date"])
    check_url(data["rule_document_url"])
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=data["customer_id"])
    if customer.status != "ACTIVE" or not customer.project_prefix:
        raise HttpError(409, "客户须有效且已配置项目编号前缀")
    before = {}
    if requirement_id:
        row = get_object_or_404(
            ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
        )
        version = data.pop("version")
        if row.version != version:
            raise HttpError(409, "需求已更新，请刷新后重试")
        if row.customer_id != data["customer_id"]:
            raise HttpError(422, "需求客户创建后不可修改")
        before = {key: getattr(row, key) for key in data}
        before["version"] = row.version
        for key, value in data.items():
            setattr(row, key, value)
        row.details = {**(row.details or {}), "source_text": source_text}
        row.version += 1
        row.save()
    else:
        # ACTIVE remains the compatibility state for the existing requirement
        # endpoint.  The explicit submit action owns the new intake transition
        # to INCOMPLETE or AVAILABLE; this avoids silently changing the legacy
        # project-creation contract while the UI migrates to the staged flow.
        row = ProjectRequirement.objects.create(
            **data,
            status="ACTIVE",
            is_legacy=False,
            details={"source_text": source_text},
        )
    record_business_operation(
        actor=actor,
        action="requirement.updated" if before else "requirement.created",
        object_type="requirement",
        object_id=row.pk,
        before=before,
        after={**data, "version": row.version},
    )
    return row


def options(actor, kind, *, search="", offset=0, limit=50):
    require_pmo(actor)
    if kind == "people":
        query = (
            Person.objects.filter(status="ACTIVE", person_type="INTERNAL")
            .exclude(employee_no__isnull=True)
            .exclude(employee_no="")
        )
        query = query.filter(Q(name__icontains=search) | Q(employee_no__icontains=search)).order_by(
            "person_id"
        )
        label = lambda row: f"{row.employee_no} · {row.name}"  # noqa: E731
    elif kind == "customers":
        query = Customer.objects.filter(
            status="ACTIVE", project_prefix__isnull=False, customer_name__icontains=search
        ).order_by("customer_id")
        label = lambda row: f"{row.customer_code} · {row.customer_name}"  # noqa: E731
    else:
        query = search_projects(
            visible_projects(actor)
            .filter(parent__isnull=True)
            .exclude(status__in=TERMINAL_PROJECT_STATUSES),
            search,
        ).order_by("project_id")
        label = lambda row: f"{row.project_code} · {row.project_name}"  # noqa: E731
    return {
        "count": query.count(),
        "items": [{"id": row.pk, "label": label(row)} for row in query[offset : offset + limit]],
    }
