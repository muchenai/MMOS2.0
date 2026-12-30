"""Phase 2 CLI adapter for Customer CRM (customers, companies, contacts & visits)."""

from __future__ import annotations

from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    OffsetPageInput,
    SearchPageInput,
    facts_digest,
    paged_output,
    read_spec,
    strict_input_from,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.iam.services import (
    finance_field_access,
    require_finance_fields,
    require_finance_workspace,
)
from modules.organization.services import lock_structure_mutation

from .customer_companies_schemas import (
    CustomerCompanyCreate,
    CustomerCompanyDeleteOut,
    CustomerCompanyOptions,
    CustomerCompanyOut,
    CustomerCompanyPage,
    CustomerCompanyUpdate,
    CustomerCompanyVersion,
)
from .customer_contacts_schemas import (
    CustomerContactCapabilities,
    CustomerContactCreate,
    CustomerContactOptions,
    CustomerContactOut,
    CustomerContactPage,
    CustomerContactProjectPage,
    CustomerContactUpdate,
    CustomerProjectPage,
    CustomerVisitCreate,
    CustomerVisitHistoryPage,
    CustomerVisitLedger,
    CustomerVisitOut,
    CustomerVisitPage,
    CustomerVisitSummary,
    CustomerVisitUpdate,
)
from .schemas import (
    CustomerCreate,
    CustomerDeleteInput,
    CustomerDeleteOut,
    CustomerInput,
    CustomerOut,
    CustomerPage,
    CustomerSummaryPage,
)

_PREFIX = "/api/v1/annotation-projects/"


# ---------------------------------------------------------------------------
# Strict Input Schemas
# ---------------------------------------------------------------------------


class CustomerIdInput(StrictSchema):
    customer_id: PositiveId


class CompanyListInput(SearchPageInput):
    customer_id: PositiveId | None = None


class CompanyOptionsInput(SearchPageInput):
    customer_id: PositiveId
    application_id: PositiveId | None = None
    project_id: PositiveId | None = None
    for_application: bool = False


class CompanyIdInput(StrictSchema):
    company_id: PositiveId


class ContactListInput(SearchPageInput):
    customer_id: PositiveId | None = None
    company_id: PositiveId | None = None


class ContactOptionsInput(SearchPageInput):
    customer_id: PositiveId
    company_id: PositiveId
    application_id: PositiveId | None = None
    project_id: PositiveId | None = None


class ContactIdInput(StrictSchema):
    contact_id: PositiveId


class ContactPageInput(OffsetPageInput):
    contact_id: PositiveId


class CustomerProjectsListInput(SearchPageInput):
    customer_id: PositiveId
    company_id: PositiveId | None = None


class VisitPageInput(OffsetPageInput):
    visit_id: PositiveId


class VisitLedgerInput(OffsetPageInput):
    customer_id: PositiveId
    company_id: PositiveId | None = None


class VisitContactOptionsInput(SearchPageInput):
    customer_id: PositiveId
    company_id: PositiveId


CustomerUpdateCliInput = strict_input_from(
    "CliCustomerUpdateInput",
    CustomerInput,
    extra_fields={"customer_id": (PositiveId, ...)},
)
CustomerDeleteCliInput = strict_input_from(
    "CliCustomerDeleteInput",
    CustomerDeleteInput,
    extra_fields={"customer_id": (PositiveId, ...)},
)
CustomerCompanyUpdateCliInput = strict_input_from(
    "CliCustomerCompanyUpdateInput",
    CustomerCompanyUpdate,
    extra_fields={"company_id": (PositiveId, ...)},
)
CustomerCompanyDeleteCliInput = strict_input_from(
    "CliCustomerCompanyDeleteInput",
    CustomerCompanyVersion,
    extra_fields={"company_id": (PositiveId, ...)},
)
CustomerContactUpdateCliInput = strict_input_from(
    "CliCustomerContactUpdateInput",
    CustomerContactUpdate,
    extra_fields={"contact_id": (PositiveId, ...)},
)
CustomerVisitCreateCliInput = strict_input_from(
    "CliCustomerVisitCreateInput",
    CustomerVisitCreate,
    extra_fields={
        "contact_id": (PositiveId, ...),
        "customer_id": (PositiveId | None, None),
        "company_id": (PositiveId | None, None),
    },
)
CustomerVisitUpdateCliInput = strict_input_from(
    "CliCustomerVisitUpdateInput",
    CustomerVisitUpdate,
    extra_fields={"visit_id": (PositiveId, ...)},
)


# ---------------------------------------------------------------------------
# Operation Specs (29 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "customer.list",
        "customer:read",
        SearchPageInput,
        paged_output(CustomerPage),
        f"GET {_PREFIX}customers",
        group="customer",
        title_zh="客户列表",
    ),
    read_spec(
        "customer.summary-fields",
        "customer:summary:read",
        SearchPageInput,
        paged_output(CustomerSummaryPage),
        f"GET {_PREFIX}customers/summary-fields",
        group="customer",
        title_zh="客户基础摘要列表",
    ),
    read_spec(
        "customer.get",
        "customer:read",
        CustomerIdInput,
        CustomerOut,
        f"GET {_PREFIX}customers/{{customer_id}}",
        group="customer",
        title_zh="客户详情",
    ),
    read_spec(
        "customer-company.list",
        "customer-company:read",
        CompanyListInput,
        paged_output(CustomerCompanyPage),
        f"GET {_PREFIX}customer-companies",
        group="customer",
        title_zh="客户公司主体列表",
    ),
    read_spec(
        "customer-company.options",
        "customer-company:read",
        CompanyOptionsInput,
        paged_output(CustomerCompanyOptions),
        f"GET {_PREFIX}customer-company-options",
        group="customer",
        title_zh="客户公司主体选项",
    ),
    read_spec(
        "customer-company.get",
        "customer-company:read",
        CompanyIdInput,
        CustomerCompanyOut,
        f"GET {_PREFIX}customer-companies/{{company_id}}",
        group="customer",
        title_zh="客户公司主体详情",
    ),
    read_spec(
        "customer-contact.capabilities",
        "customer-contact:read",
        EmptyInput,
        CustomerContactCapabilities,
        f"GET {_PREFIX}customer-contacts/capabilities",
        group="customer",
        title_zh="客户联系人权限能力",
    ),
    read_spec(
        "customer-contact.list",
        "customer-contact:read",
        ContactListInput,
        paged_output(CustomerContactPage),
        f"GET {_PREFIX}customer-contacts",
        group="customer",
        title_zh="客户联系人列表",
    ),
    read_spec(
        "customer-contact.options",
        "customer-contact:read",
        ContactOptionsInput,
        paged_output(CustomerContactOptions),
        f"GET {_PREFIX}customer-contact-options",
        group="customer",
        title_zh="客户联系人选项",
    ),
    read_spec(
        "customer-contact.get",
        "customer-contact:read",
        ContactIdInput,
        CustomerContactOut,
        f"GET {_PREFIX}customer-contacts/{{contact_id}}",
        group="customer",
        title_zh="客户联系人详情",
    ),
    read_spec(
        "customer-contact.projects",
        "customer-contact:read",
        ContactPageInput,
        paged_output(CustomerContactProjectPage),
        f"GET {_PREFIX}customer-contacts/{{contact_id}}/projects",
        group="customer",
        title_zh="客户联系人关联项目",
    ),
    read_spec(
        "customer-contact.visit-summary",
        "customer-visit:read",
        ContactIdInput,
        CustomerVisitSummary,
        f"GET {_PREFIX}customer-contacts/{{contact_id}}/visit-summary",
        group="customer",
        title_zh="客户联系人拜访汇总",
    ),
    read_spec(
        "customer-contact.visits.list",
        "customer-visit:read",
        ContactPageInput,
        paged_output(CustomerVisitPage),
        f"GET {_PREFIX}customer-contacts/{{contact_id}}/visits",
        group="customer",
        title_zh="客户联系人拜访记录列表",
    ),
    read_spec(
        "customer-projects.list",
        "customer-contact:read",
        CustomerProjectsListInput,
        paged_output(CustomerProjectPage),
        f"GET {_PREFIX}customer-projects",
        group="customer",
        title_zh="客户关联项目列表",
    ),
    read_spec(
        "customer-visit.list",
        "customer-visit:read",
        VisitLedgerInput,
        paged_output(CustomerVisitLedger),
        f"GET {_PREFIX}customer-visits",
        group="customer",
        title_zh="客户拜访记录列表",
    ),
    read_spec(
        "customer-visit.contact-options",
        "customer-visit:read",
        VisitContactOptionsInput,
        paged_output(CustomerContactOptions),
        f"GET {_PREFIX}customer-visit-contact-options",
        group="customer",
        title_zh="拜访联系人选项",
    ),
    read_spec(
        "customer-visit.history",
        "customer-visit:read",
        VisitPageInput,
        paged_output(CustomerVisitHistoryPage),
        f"GET {_PREFIX}customer-visits/{{visit_id}}/history",
        group="customer",
        title_zh="客户拜访记录修改历史",
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "customer.create",
        "customer:write",
        CustomerCreate,
        CustomerOut,
        f"POST {_PREFIX}customers",
        group="customer",
        title_zh="新增客户档案",
    ),
    write_spec(
        "customer.update",
        "customer:write",
        CustomerUpdateCliInput,
        CustomerOut,
        f"PATCH {_PREFIX}customers/{{customer_id}}",
        group="customer",
        title_zh="修改客户档案",
    ),
    write_spec(
        "customer.sync.retry",
        "customer:write",
        CustomerIdInput,
        CustomerOut,
        f"POST {_PREFIX}customers/{{customer_id}}/sync/retry",
        group="customer",
        title_zh="重试客户财务同步",
    ),
    write_spec(
        "customer-company.create",
        "customer-company:write",
        CustomerCompanyCreate,
        CustomerCompanyOut,
        f"POST {_PREFIX}customer-companies",
        group="customer",
        title_zh="新增客户公司主体",
    ),
    write_spec(
        "customer-company.sync.retry",
        "customer-company:write",
        CompanyIdInput,
        CustomerCompanyOut,
        f"POST {_PREFIX}customer-companies/{{company_id}}/sync/retry",
        group="customer",
        title_zh="重试公司主体财务同步",
    ),
    write_spec(
        "customer-contact.create",
        "customer-contact:write",
        CustomerContactCreate,
        CustomerContactOut,
        f"POST {_PREFIX}customer-contacts",
        group="customer",
        title_zh="新增客户联系人",
    ),
    write_spec(
        "customer-contact.update",
        "customer-contact:write",
        CustomerContactUpdateCliInput,
        CustomerContactOut,
        f"PATCH {_PREFIX}customer-contacts/{{contact_id}}",
        group="customer",
        title_zh="修改客户联系人",
    ),
    write_spec(
        "customer-contact.visits.create",
        "customer-visit:write",
        CustomerVisitCreateCliInput,
        CustomerVisitOut,
        f"POST {_PREFIX}customer-contacts/{{contact_id}}/visits",
        group="customer",
        title_zh="登记客户拜访记录",
    ),
    write_spec(
        "customer-visit.update",
        "customer-visit:write",
        CustomerVisitUpdateCliInput,
        CustomerVisitOut,
        f"PATCH {_PREFIX}customer-visits/{{visit_id}}",
        group="customer",
        title_zh="修改客户拜访记录",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "customer.delete",
        "customer:delete",
        CustomerDeleteCliInput,
        CustomerDeleteOut,
        f"DELETE {_PREFIX}customers/{{customer_id}}",
        group="customer",
        title_zh="删除客户档案",
        confirmation_mode="session",
    ),
    write_spec(
        "customer-company.update",
        "customer-company:update",
        CustomerCompanyUpdateCliInput,
        CustomerCompanyOut,
        f"PATCH {_PREFIX}customer-companies/{{company_id}}",
        group="customer",
        title_zh="变更或停用客户公司主体",
        confirmation_mode="session",
    ),
    write_spec(
        "customer-company.delete",
        "customer-company:delete",
        CustomerCompanyDeleteCliInput,
        CustomerCompanyDeleteOut,
        f"DELETE {_PREFIX}customer-companies/{{company_id}}",
        group="customer",
        title_zh="删除客户公司主体",
        confirmation_mode="session",
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS
SPECS_BY_ID = {spec.command_id: spec for spec in ALL_SPECS}
READ_IDS = frozenset(spec.command_id for spec in _READ_SPECS)
WRITE_IDS = frozenset(spec.command_id for spec in _WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in _SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


# ---------------------------------------------------------------------------
# Read Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "customer.list":
        return with_pagination(services.customers(actor, **params), params)
    if command_id == "customer.summary-fields":
        return with_pagination(services.customer_summary(actor, **params), params)
    if command_id == "customer.get":
        return services.customer_detail(actor, params["customer_id"])
    if command_id == "customer-company.list":
        return with_pagination(services.customer_companies(actor, **params), params)
    if command_id == "customer-company.options":
        return with_pagination(services.customer_company_options(actor, **params), params)
    if command_id == "customer-company.get":
        return services.customer_company_detail(actor, params["company_id"])
    if command_id == "customer-contact.capabilities":
        return services.customer_contact_capabilities(actor)
    if command_id == "customer-contact.list":
        return with_pagination(services.customer_contacts(actor, **params), params)
    if command_id == "customer-contact.options":
        return with_pagination(services.customer_contact_options(actor, **params), params)
    if command_id == "customer-contact.get":
        return services.customer_contact_detail(actor, params["contact_id"])
    if command_id == "customer-contact.projects":
        return with_pagination(
            services.customer_contact_projects(
                actor, params["contact_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    if command_id == "customer-contact.visit-summary":
        return services.customer_visit_summary(actor, params["contact_id"])
    if command_id == "customer-contact.visits.list":
        return with_pagination(
            services.customer_visits(
                actor, params["contact_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    if command_id == "customer-projects.list":
        return with_pagination(services.customer_projects(actor, **params), params)
    if command_id == "customer-visit.list":
        return with_pagination(services.customer_visit_ledger(actor, **params), params)
    if command_id == "customer-visit.contact-options":
        return with_pagination(services.customer_visit_contact_options(actor, **params), params)
    if command_id == "customer-visit.history":
        return with_pagination(
            services.customer_visit_history(
                actor, params["visit_id"], offset=params["offset"], limit=params["limit"]
            ),
            params,
        )
    raise ValueError(f"Unknown customer read command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "customer.create":
        out = services.save_customer(actor, params)
        return {"customer_id": out["customer_id"]}, out
    if command_id == "customer.update":
        customer_id = params["customer_id"]
        body = {k: v for k, v in params.items() if k != "customer_id"}
        out = services.save_customer(actor, body, customer_id=customer_id)
        return {"customer_id": customer_id}, out
    if command_id == "customer.sync.retry":
        customer_id = params["customer_id"]
        out = services.retry_customer_finance_sync(actor, customer_id)
        return {"customer_id": customer_id}, out
    if command_id == "customer-company.create":
        out = services.save_customer_company(actor, params)
        return {"company_id": out["company_id"]}, out
    if command_id == "customer-company.sync.retry":
        company_id = params["company_id"]
        out = services.retry_company_finance_sync(actor, company_id)
        return {"company_id": company_id}, out
    if command_id == "customer-contact.create":
        out = services.create_customer_contact(actor, params)
        return {"contact_id": out["id"]}, out
    if command_id == "customer-contact.update":
        contact_id = params["contact_id"]
        body = {k: v for k, v in params.items() if k != "contact_id"}
        out = services.update_customer_contact(actor, contact_id, body)
        return {"contact_id": contact_id}, out
    if command_id == "customer-contact.visits.create":
        body = dict(params)
        contact_id = body.pop("contact_id")
        customer_id = body.pop("customer_id", None)
        company_id = body.pop("company_id", None)
        out = services.create_customer_visit(
            actor, contact_id, body, customer_id=customer_id, company_id=company_id
        )
        return {"visit_id": out["id"]}, out
    if command_id == "customer-visit.update":
        visit_id = params["visit_id"]
        body = {k: v for k, v in params.items() if k != "visit_id"}
        out = services.update_customer_visit(actor, visit_id, body)
        return {"visit_id": visit_id}, out
    raise ValueError(f"Unknown customer write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services
    from .models import CustomerContactVisit
    from .use_cases.customer_access import require_customer_operation
    from .use_cases.customer_contacts import _require, _visit_out

    if command_id in {"customer.sync.retry", "customer-company.sync.retry"}:
        require_customer_operation(actor, "edit_customer", require_view=True)
        require_finance_workspace(actor)
    if command_id in {"customer.create", "customer.update", "customer.sync.retry"}:
        return services.customer_detail(actor, reference["customer_id"])
    if command_id in {"customer-company.create", "customer-company.sync.retry"}:
        return services.customer_company_detail(actor, reference["company_id"])
    if command_id in {"customer-contact.create", "customer-contact.update"}:
        return services.customer_contact_detail(actor, reference["contact_id"])
    if command_id in {"customer-contact.visits.create", "customer-visit.update"}:
        _require(actor, "can_view_visits")
        visit = get_object_or_404(
            CustomerContactVisit.objects.select_related("contact__company"),
            pk=reference["visit_id"],
        )
        return _visit_out(visit)
    raise ValueError(f"Unknown customer write result: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive (Session-Confirmed) Preview / Execute / Result
# ---------------------------------------------------------------------------


def _preview_field(actor, field, value, snapshot):
    # Confirmation compares bindings and reuses saved impact. A revoked field
    # must invalidate the old preview even if the underlying record is unchanged.
    if finance_field_access(actor, "customer")[field]["read"] == "full":
        return value, facts_digest(snapshot)
    return None, facts_digest((snapshot, "hidden"))


def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from .models import Customer, CustomerCompany
    from .use_cases.customer_access import require_customer_operation
    from .use_cases.customer_companies import (
        _require_unreferenced,
        company_snapshot,
        require_company_write,
    )

    spec = SPECS_BY_ID[command_id]
    canonical = spec.input_schema.model_validate(params).model_dump(mode="json", exclude_unset=True)

    if lock:
        lock_structure_mutation()

    if command_id == "customer.delete":
        require_customer_operation(actor, "delete_customer", require_view=True)
        qs = Customer.objects.select_for_update() if lock else Customer.objects
        customer = get_object_or_404(qs, pk=canonical["customer_id"])
        if customer.version != canonical["version"]:
            raise HttpError(409, "客户资料已更新，请重新读取后删除")
        state = {
            "customer_id": customer.pk,
            "customer_code": customer.customer_code,
            "customer_name": customer.customer_name,
            "version": customer.version,
            "status": customer.status,
        }
        name, digest = _preview_field(actor, "customer_name", customer.customer_name, state)
        return SensitivePreview(
            canonical,
            {
                "customer_id": customer.pk,
                "version": customer.version,
                "facts_digest": digest,
            },
            {
                "action": command_id,
                "customer_id": customer.pk,
                "name": name,
                "version": customer.version,
            },
        )

    if command_id == "customer-company.update":
        body = {key: value for key, value in canonical.items() if key != "company_id"}
        require_company_write(actor, body, creating=False)
        if set(body) == {"version"}:
            raise HttpError(422, "请提供需要修改的公司主体字段")
        qs = CustomerCompany.objects.select_related("customer")
        company = get_object_or_404(
            qs.select_for_update() if lock else qs, pk=canonical["company_id"]
        )
        if company.version != canonical["version"]:
            raise HttpError(409, "公司主体资料已更新，请重新读取后保存")
        if company.status == "INACTIVE" and canonical.get("status") == "ACTIVE":
            raise HttpError(409, "已停用公司主体不能重新启用")
        status, digest = _preview_field(actor, "status", company.status, company_snapshot(company))
        return SensitivePreview(
            canonical,
            {
                "company_id": company.pk,
                "version": company.version,
                "facts_digest": digest,
            },
            {
                "action": command_id,
                "company_id": company.pk,
                "from_status": status,
                **{
                    k: v
                    for k, v in canonical.items()
                    if k not in {"company_id", "taxpayer_id", "bank_account"}
                },
                **({"taxpayer_id_updated": True} if "taxpayer_id" in canonical else {}),
                **({"bank_account_updated": True} if "bank_account" in canonical else {}),
            },
        )

    if command_id == "customer-company.delete":
        require_customer_operation(actor, "delete_customer", require_view=True)
        qs = CustomerCompany.objects.select_related("customer")
        company = get_object_or_404(
            qs.select_for_update() if lock else qs, pk=canonical["company_id"]
        )
        if company.version != canonical["version"]:
            raise HttpError(409, "公司主体资料已更新，请重新读取后删除")
        _require_unreferenced(company)
        name, digest = _preview_field(
            actor, "customer_name", company.short_name, company_snapshot(company)
        )
        return SensitivePreview(
            canonical,
            {
                "company_id": company.pk,
                "version": company.version,
                "facts_digest": digest,
            },
            {
                "action": command_id,
                "company_id": company.pk,
                "name": name,
                "version": company.version,
            },
        )

    raise ValueError(f"Unknown customer sensitive command: {command_id}")


def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    from . import services
    from .use_cases.customer_access import require_customer_operation
    from .use_cases.customer_companies import require_company_write

    if command_id in {"customer.delete", "customer-company.delete"}:
        require_customer_operation(actor, "delete_customer", require_view=True)
        if impact.get("name") is not None:
            require_finance_fields(actor, "customer", ["customer_name"], action="view")
        key = "customer_id" if command_id == "customer.delete" else "company_id"
        return {key: params[key]}
    if command_id == "customer-company.update":
        body = {key: value for key, value in params.items() if key != "company_id"}
        require_company_write(actor, body, creating=False)
        if impact.get("from_status") is not None:
            require_finance_fields(actor, "customer", ["status"], action="view")
        return services.customer_company_detail(actor, params["company_id"])
    raise ValueError(f"Unknown customer sensitive authorize_plan: {command_id}")


@transaction.atomic
def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared):
    from . import services

    spec = SPECS_BY_ID[command_id]
    data = spec.input_schema.model_validate(params).model_dump(mode="json", exclude_unset=True)

    if command_id == "customer.delete":
        customer_id = data["customer_id"]
        out = services.delete_customer(actor, customer_id, version=data["version"])
        return {"customer_id": customer_id}, out
    if command_id == "customer-company.update":
        company_id = data.pop("company_id")
        out = services.save_customer_company(actor, data, company_id=company_id)
        return {"company_id": company_id}, out
    if command_id == "customer-company.delete":
        company_id = data.pop("company_id")
        out = services.delete_customer_company(actor, company_id, data)
        return {"company_id": company_id}, out
    raise ValueError(f"Unknown customer sensitive execute: {command_id}")


def sensitive_result(actor, command_id: str, reference: dict):
    from . import services
    from .use_cases.customer_access import require_customer_operation

    if command_id == "customer.delete":
        require_customer_operation(actor, "delete_customer", require_view=True)
        return {"customer_id": reference["customer_id"], "deleted": True}
    if command_id == "customer-company.update":
        return services.customer_company_detail(actor, reference["company_id"])
    if command_id == "customer-company.delete":
        require_customer_operation(actor, "delete_customer", require_view=True)
        return {"company_id": reference["company_id"], "deleted": True}
    raise ValueError(f"Unknown customer sensitive result: {command_id}")
