"""Canonical company subjects with narrow selectors and financial field authorization."""

import hashlib
import json
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q, Subquery, Value
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import (
    business_has_permission,
    business_permissions_enabled,
    finance_authorization,
    finance_field_access,
    finance_workspace_allowed,
    mask_finance_value,
    project_has_permission,
)
from modules.organization.services import lock_structure_mutation

from ..customer_companies_schemas import (
    CustomerCompanyCreate,
    CustomerCompanyUpdate,
    CustomerCompanyVersion,
)
from ..customer_names import company_taxpayer_key
from ..models import (
    Customer,
    CustomerCompany,
    CustomerCompanyCodeReservation,
    CustomerCompanyMutation,
    CustomerCompanyNumberSequence,
    Project,
    ProjectCustomerHistory,
    ProjectInitiationRequest,
)
from .access import visible_projects
from .customer_access import customer_allowed, require_customer_operation
from .finance_projection import require_payload
from .project_read_authorization import ProjectReadAuthorization

FIELD_MAP = {
    "company_code": "customer_code",
    "short_name": "customer_name",
    "full_name": "customer_full_name",
    "customer_id": "customer_name",
    "taxpayer_id": "taxpayer_id",
    "invoice_project_name": "invoice_project_name",
    "tax_classification_code": "tax_classification_code",
    "payment_terms_days": "payment_terms_days",
    "status": "status",
}


def _audited_company_write(function):
    @wraps(function)
    def wrapped(actor, *args, **kwargs):
        try:
            return function(actor, *args, **kwargs)
        except Exception as error:
            record_business_operation(
                actor=actor,
                action="company.denied"
                if isinstance(error, PermissionDenied)
                else "company.failed",
                object_type="customer_company",
                object_id=kwargs.get("company_id")
                or (args[0] if args and isinstance(args[0], int) else 0),
                after={"operation": function.__name__},
                reason=type(error).__name__,
            )
            raise

    return wrapped


def company_for_customer(customer_id, company_id, *, lock=False):
    rows = CustomerCompany.objects.select_related("customer")
    if lock:
        rows = rows.select_for_update(of=("self",))
    company = get_object_or_404(rows, pk=company_id)
    if company.customer_id != customer_id:
        raise HttpError(422, "公司主体与所属客户不一致")
    return company


def company_snapshot(company):
    return {
        "company_id": company.pk,
        "company_code": company.company_code,
        "customer_id": company.customer_id,
        "customer_code": company.customer.customer_code,
        "customer_name": company.customer.customer_name,
        **{
            field: getattr(company, field)
            for field in FIELD_MAP
            if field not in {"company_code", "customer_id"}
        },
        "version": company.version,
    }


def basic_company_snapshot(company):
    snapshot = company_snapshot(company)
    return {
        key: snapshot[key]
        for key in (
            "company_id",
            "company_code",
            "customer_id",
            "customer_code",
            "customer_name",
            "short_name",
            "full_name",
            "status",
        )
    }


def _can_retry_sync(actor):
    return finance_workspace_allowed(actor) and customer_allowed(
        actor, "edit_customer", require_view=True
    )


def _result(actor, company, *, access=None, retry_allowed=None, duplicate_names=None):
    from .company_finance_sync import company_sync_status

    access = access if access is not None else finance_field_access(actor, "customer")
    result = company_snapshot(company)
    mapping = FIELD_MAP | {"customer_code": "customer_code", "customer_name": "customer_name"}
    field_access = {}
    for field, canonical in mapping.items():
        if field == "customer_id":
            continue
        decision = access[canonical]
        field_access[field] = decision
        if decision["read"] == "masked":
            result[field] = mask_finance_value("customer", canonical, result[field])
        elif decision["read"] != "full":
            result[field] = None
    collision = access["customer_full_name"]["read"] == "full" and (
        company.full_name in duplicate_names
        if duplicate_names is not None
        else CustomerCompany.objects.filter(full_name=company.full_name)
        .exclude(pk=company.pk)
        .exists()
    )
    return result | {
        **company_sync_status(company),
        "can_retry_sync": retry_allowed if retry_allowed is not None else _can_retry_sync(actor),
        "created_at": company.created_at,
        "updated_at": company.updated_at,
        "field_access": field_access,
        "warnings": ["存在公司全称相同的其他主体，请核对公司资料"] if collision else [],
    }


def customer_companies(actor, *, customer_id=None, search="", offset=0, limit=50):
    from ..models import CompanyFinanceSync

    require_customer_operation(actor, "view_customers")
    access = finance_field_access(actor, "customer")
    rows = CustomerCompany.objects.select_related("customer")
    if customer_id is not None:
        rows = rows.filter(customer_id=customer_id)
    if search:
        query = Q(pk__in=[])
        for field in ("company_code", "short_name", "full_name", "taxpayer_id"):
            if access[FIELD_MAP[field]]["read"] == "full":
                query |= Q(**{field + "__icontains": search})
        rows = rows.filter(query)
    total = rows.count()
    pending = CompanyFinanceSync.objects.filter(company_id=OuterRef("pk")).exclude(
        status="COMPLETE"
    )
    failed = pending.filter(status="FAILED")
    page = list(
        rows.annotate(
            _sync_pending=Exists(pending),
            _sync_failed=Exists(failed),
            _sync_error=Subquery(failed.order_by("pk").values("error")[:1]),
        ).order_by("pk")[offset : offset + limit]
    )
    duplicate_names = set()
    if access["customer_full_name"]["read"] == "full":
        duplicate_names = set(
            CustomerCompany.objects.filter(full_name__in={row.full_name for row in page})
            .values("full_name")
            .annotate(total=Count("pk"))
            .filter(total__gt=1)
            .values_list("full_name", flat=True)
        )
    retry_allowed = _can_retry_sync(actor)
    return {
        "count": total,
        "items": [
            _result(
                actor,
                row,
                access=access,
                retry_allowed=retry_allowed,
                duplicate_names=duplicate_names,
            )
            for row in page
        ],
    }


def customer_company_detail(actor, company_id):
    require_customer_operation(actor, "view_customers")
    return _result(
        actor, get_object_or_404(CustomerCompany.objects.select_related("customer"), pk=company_id)
    )


def customer_company_options(
    actor,
    *,
    customer_id,
    application_id=None,
    project_id=None,
    for_application=False,
    search="",
    offset=0,
    limit=50,
):
    if not finance_authorization(actor).valid_actor:
        raise PermissionDenied
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")
    if sum((application_id is not None, project_id is not None, for_application)) > 1:
        raise HttpError(422, "只允许一个选择上下文")
    if application_id is not None:
        from .customer_contacts import require_application_customer_selection

        require_application_customer_selection(actor, application_id)
    elif project_id is not None:
        permitted = (
            business_has_permission if business_permissions_enabled() else project_has_permission
        )
        if permitted(actor, "annotation.change_project_company"):
            project = get_object_or_404(Project.objects.filter(is_legacy=False), pk=project_id)
            if not permitted(
                actor, "annotation.change_project_company", owner_person_id=project.pm_id
            ):
                raise PermissionDenied
        else:
            project = get_object_or_404(
                visible_projects(actor, authorization=ProjectReadAuthorization(actor)),
                pk=project_id,
            )
        if project.customer_id != customer_id:
            raise HttpError(422, "候选客户与项目不一致")
    elif for_application:
        from .customer_contacts import require_new_customer_selection

        require_new_customer_selection(actor)
    elif not any(
        customer_allowed(actor, operation)
        for operation in ("view_customers", "create_customer", "edit_customer")
    ):
        authorization = ProjectReadAuthorization(actor)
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
        if (
            not customer_domain
            and not visible_projects(actor, authorization=authorization)
            .filter(customer_id=customer_id)
            .exists()
        ):
            raise PermissionDenied
    get_object_or_404(Customer, pk=customer_id)
    rows = (
        CustomerCompany.objects.select_related("customer")
        .filter(customer_id=customer_id)
        .filter(
            Q(company_code__icontains=search)
            | Q(short_name__icontains=search)
            | Q(full_name__icontains=search)
        )
    )
    return {
        "count": rows.count(),
        "items": [
            basic_company_snapshot(row) for row in rows.order_by("pk")[offset : offset + limit]
        ],
    }


def company_references(company):
    """Inspect current FKs and the saved application/project history envelopes."""
    categories = []
    for relation in CustomerCompany._meta.related_objects:
        if relation.related_model._base_manager.filter(
            **{relation.field.attname: company.pk}
        ).exists():
            categories.append(relation.related_model._meta.label)
    for model, fields in (
        (ProjectInitiationRequest, ("details", "snapshot", "inheritance_snapshot")),
        (ProjectCustomerHistory, ("before", "after")),
    ):
        for field in fields:
            if model.objects.filter(
                Q(**{f"{field}__company_id__in": [company.pk, str(company.pk)]})
                | Q(**{f"{field}__company_snapshot__company_id__in": [company.pk, str(company.pk)]})
            ).exists():
                categories.append(model._meta.label)
                break
    return sorted(set(categories))


COMPANY_REFERENCE_LABELS = {
    "annotation.Project": "项目",
    "annotation.CustomerContact": "客户联系人",
    "annotation.CustomerContactVisit": "拜访记录",
    "annotation.ProjectInitiationRequest": "立项申请",
    "annotation.ApplicationCustomerCompanyReference": "立项申请",
    "annotation.ProjectCustomerHistory": "项目客户变更历史",
    "annotation.AcceptanceBatch": "阶段验收",
    "annotation.AcceptanceApprovalGroup": "合并验收组",
    "annotation.BillingApplication": "开票申请",
    "annotation.AcceptanceBillingRequest": "验收开票单",
    "annotation.SettlementDocument": "发票/结算单据",
    "annotation.CompanyHistoricalReview": "历史主体复核记录",
    "annotation.CompanyHistoricalAttribution": "历史主体归属记录",
    "annotation.CompanyFinanceSync": "财务同步记录",
}


def _company_reference_label(model_label: str) -> str:
    return COMPANY_REFERENCE_LABELS.get(model_label, "业务记录")


def _require_unreferenced(company):
    references = company_references(company)
    if references:
        labels = sorted({_company_reference_label(label) for label in references})
        raise HttpError(
            409, "公司主体存在业务或历史引用，不能删除或变更所属客户：" + "、".join(labels)
        )


def require_company_write(actor, data, *, creating: bool):
    if creating:
        require_customer_operation(actor, "create_customer")
    else:
        require_customer_operation(actor, "view_customers")
        if "status" in data:
            require_customer_operation(actor, "set_customer_status")
        if set(data) - {"status", "version"}:
            require_customer_operation(actor, "edit_customer")
    require_payload(actor, "customer", data, aliases=FIELD_MAP)


@_audited_company_write
@transaction.atomic
def save_customer_company(actor, data, *, company_id=None):
    lock_structure_mutation()
    require_company_write(actor, data, creating=company_id is None)
    payload = validated(
        CustomerCompanyUpdate if company_id is not None else CustomerCompanyCreate, data
    )
    if company_id is not None:
        payload = {key: value for key, value in payload.items() if key in data}
        if set(payload) == {"version"}:
            raise HttpError(422, "请提供需要修改的公司主体字段")
    for field, value in payload.items():
        if field != "payment_terms_days" and value is None and field != "idempotency_key":
            raise HttpError(422, "公司主体字段不能为空")
    if "taxpayer_id" in payload and not payload["taxpayer_id"].strip():
        raise HttpError(422, "纳税人识别号不能为空")
    key = payload.pop("idempotency_key", None)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if key:
        previous = CustomerCompanyMutation.objects.filter(actor=actor, key=key).first()
        if previous:
            if previous.payload_hash != digest:
                raise HttpError(409, "幂等键已用于其他公司主体资料")
            company = (
                CustomerCompany.objects.select_related("customer")
                .filter(pk=previous.company_id)
                .first()
            )
            if company is None:
                raise HttpError(409, "该创建操作对应公司主体已删除")
            record_business_operation(
                actor=actor,
                action="company.replayed",
                object_type="customer_company",
                object_id=company.pk,
                after={"operation": "create"},
            )
            if not customer_allowed(actor, "view_customers"):
                # A create-only caller receives its original receipt, not later edits.
                for field, value in payload.items():
                    setattr(company, field, value)
                company.version = 1
                company.status = "ACTIVE"
                company.updated_at = company.created_at
            return _result(actor, company)
    company = (
        get_object_or_404(CustomerCompany.objects.select_for_update(), pk=company_id)
        if company_id is not None
        else None
    )
    before = company_snapshot(company) if company else {}
    if company:
        if company.version != payload.pop("version"):
            raise HttpError(409, "公司主体资料已更新，请重新读取后保存")
        if company.status == "INACTIVE" and payload.get("status") == "ACTIVE":
            raise HttpError(409, "已停用公司主体不能重新启用")
        if "customer_id" in payload and payload["customer_id"] != company.customer_id:
            _require_unreferenced(company)
    customer_id = payload.get("customer_id", company.customer_id if company else None)
    from .company_history import require_current_customer

    require_current_customer(customer_id)
    get_object_or_404(Customer.objects.select_for_update(), pk=customer_id)
    tax = payload.get("taxpayer_id", company.taxpayer_id if company else "")
    duplicates = CustomerCompany.objects.alias(tax_key=company_taxpayer_key("taxpayer_id")).filter(
        tax_key=company_taxpayer_key(Value(tax))
    )
    if company:
        duplicates = duplicates.exclude(pk=company.pk)
    if duplicates.exists():
        raise HttpError(409, "纳税人识别号已存在，请查询并复用已有公司主体")
    try:
        with transaction.atomic():
            if company:
                for field, value in payload.items():
                    setattr(company, field, value)
                company.version += 1
                company.save()
            else:
                sequence, _ = CustomerCompanyNumberSequence.objects.get_or_create(key="company")
                sequence = CustomerCompanyNumberSequence.objects.select_for_update().get(
                    pk=sequence.pk
                )
                while True:
                    sequence.value += 1
                    code = f"ZT{sequence.value:06d}"
                    if not (
                        CustomerCompany.objects.filter(company_code=code).exists()
                        or CustomerCompanyCodeReservation.objects.filter(pk=code).exists()
                    ):
                        break
                sequence.save(update_fields=["value"])
                CustomerCompanyCodeReservation.objects.create(code=code)
                company = CustomerCompany.objects.create(company_code=code, **payload)
    except IntegrityError as error:
        if (
            getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
            == "company_taxpayer_normalized_uq"
        ):
            raise HttpError(409, "纳税人识别号已存在") from None
        raise
    if key:
        CustomerCompanyMutation.objects.create(
            actor=actor, key=key, payload_hash=digest, company_id=company.pk
        )
    from .company_finance_sync import FINANCE_FIELDS, schedule_company_finance_sync

    if before and any(before[field] != getattr(company, field) for field in FINANCE_FIELDS):
        schedule_company_finance_sync(
            actor,
            company,
            recalculate_dates=before["payment_terms_days"] != company.payment_terms_days,
        )
    record_business_operation(
        actor=actor,
        action="company.updated" if before else "company.created",
        object_type="customer_company",
        object_id=company.pk,
        before=before,
        after=company_snapshot(company),
    )
    return _result(actor, company)


@_audited_company_write
@transaction.atomic
def delete_customer_company(actor, company_id, data):
    lock_structure_mutation()
    require_customer_operation(actor, "delete_customer", require_view=True)
    payload = validated(CustomerCompanyVersion, data)
    company = CustomerCompany.objects.select_for_update().filter(pk=company_id).first()
    if company is None:
        return {"company_id": company_id, "deleted": True}
    if company.version != payload["version"]:
        raise HttpError(409, "公司主体资料已更新，请重新读取后删除")
    _require_unreferenced(company)
    before = company_snapshot(company)
    CustomerCompanyCodeReservation.objects.get_or_create(code=company.company_code)
    try:
        company.delete()
    except ProtectedError:
        raise HttpError(409, "公司主体存在业务引用，不能删除") from None
    record_business_operation(
        actor=actor,
        action="company.deleted",
        object_type="customer_company",
        object_id=company_id,
        before=before,
        after={},
    )
    return {"company_id": company_id, "deleted": True}
