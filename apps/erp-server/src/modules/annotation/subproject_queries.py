"""Creation-only parent projections; never grant full project or financial access."""

import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.hr.models import Person
from modules.iam.services import (
    APPLICATION_OPERATIONS,
    active_person_id,
    application_scope_allows,
    business_permissions_enabled,
    project_authorization_summary,
)

from .flow_revision import new_flow_revision
from .models import Customer, Project
from .project_roles import assignment_people
from .subproject_schemas import SubprojectParentQuery

CREATE = "annotation.create_subproject"
ROLE_FIELDS = ("deputy_pm", "mentor_pm")
# Source-of-truth Project business fields only. No IDs/codes/state/end dates,
# workflow versions, requirement/trial/quote/finance facts or file/source bindings.
INHERITED_FIELDS = {
    "customer_id": "customer_id",
    "purpose": "purpose",
    "remarks": "remarks",
    "management_document_url": "management_document_url",
    "key_progress": "key_progress",
    "task_type": "business_type",
    "security_level": "confidentiality_level",
    "risk_level": "risk_level",
    "execution_plan": "execution_plan",
    "terminal": "terminal",
    "project_tag": "project_tag",
    "start_date": "started_on",
}


def own_scope(scope):
    return scope in {"self", "all"}


def subproject_creator(actor, *, flow_revision=None):
    from .use_cases.pmo_initiation import pmo_initiation_allowed, require_pmo_initiator

    revision = new_flow_revision() if flow_revision is None else flow_revision
    if revision < 7:
        require_pmo_initiator(actor)
    person_id = active_person_id(actor)
    person = (
        Person.objects.filter(pk=person_id, status="ACTIVE", person_type="INTERNAL")
        .exclude(employee_no="")
        .first()
    )
    if not person or not person.employee_no:
        raise PermissionDenied
    granular = business_permissions_enabled()
    summary = project_authorization_summary(actor, granular=granular, permission_codes=(CREATE,))
    scopes = summary["scopes"]
    if scopes.get(CREATE, "none") == "none":
        raise PermissionDenied
    if revision >= 7 and not pmo_initiation_allowed(actor) and not own_scope(scopes.get(CREATE)):
        raise PermissionDenied
    application_context = summary.get("application_context", {"person_id": None, "operations": {}})
    required = (
        ("annotation.view_application", "annotation.edit_application")
        if granular
        else ("annotation.view_project",)
    )
    if not all(
        application_scope_allows(
            application_context, code, owner_person_id=person.pk, assigned=False
        )
        if granular and code in APPLICATION_OPERATIONS
        else own_scope(scopes.get(code))
        for code in required
    ):
        raise PermissionDenied
    return person


def parent_queryset():
    return (
        Project.objects.filter(parent__isnull=True)
        .exclude(status="VOIDED")
        .select_related("customer", "pm", *ROLE_FIELDS)
        .prefetch_related("role_assignments__person")
    )


def subproject_parent_allowed(parent, *, person_id, pmo_entry):
    # PMO entry authority is checked by the caller. A saved PM entry keeps its
    # owner restriction even if the initiator later acquires PMO permissions.
    return bool(person_id and (pmo_entry or parent and parent.pm_id == person_id))


def require_subproject_parent(parent, *, person_id, pmo_entry):
    if not subproject_parent_allowed(parent, person_id=person_id, pmo_entry=pmo_entry):
        raise PermissionDenied


def parent_for_inheritance(parent_id, *, lock=False):
    query = Project.objects.select_for_update() if lock else Project.objects
    # Lock only Project: nullable role joins cannot be locked on PostgreSQL.
    parent = get_object_or_404(query, pk=parent_id)
    if (
        parent.parent_id is not None
        or parent.project_type != "ORDINARY"
        or parent.status == "VOIDED"
    ):
        raise HttpError(422, "请选择有效的主项目")
    return parent


def inheritance(parent):
    snapshot = {name: getattr(parent, source) for name, source in INHERITED_FIELDS.items()}
    snapshot.update(
        customer_name=parent.customer.customer_name,
        customer_code=parent.customer.customer_code,
        main_project_name=parent.project_name,
        pm_id=parent.pm_id,
        pm_name=parent.pm.name if parent.pm_id else "",
        pm_employee_no=parent.pm.employee_no if parent.pm_id else "",
    )
    for role in ROLE_FIELDS:
        person = getattr(parent, role)
        snapshot.update(
            {
                f"{role}_id": person.pk if person else None,
                role: person.name if person else "",
                f"{role}_employee_no": person.employee_no if person else "",
            }
        )
    snapshot.update(assignment_people(parent))
    snapshot = json.loads(json.dumps(snapshot, cls=DjangoJSONEncoder))
    frozen = {"parent_id": parent.pk, "parent_version": parent.version, "snapshot": snapshot}
    # Existing submitted applications carry this digest. Retain the retired field
    # only in the hash input so removing its UI does not invalidate those approvals.
    token_source = {
        **frozen,
        "snapshot": {**snapshot, "customer_manager": parent.customer_manager},
    }
    token = hashlib.sha256(
        json.dumps(token_source, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {**frozen, "inheritance_token": token}


def subproject_parent_options(actor, query):
    from .use_cases.pmo_initiation import pmo_initiation_allowed

    person = subproject_creator(actor)
    data = validated(SubprojectParentQuery, query)
    rows = parent_queryset().filter(project_type="ORDINARY")
    if not pmo_initiation_allowed(actor):
        rows = rows.filter(pm_id=person.pk)
    search = data["search"].strip()
    if search:
        rows = rows.filter(Q(project_name__icontains=search) | Q(project_code__icontains=search))
    return {
        "count": rows.count(),
        "items": [
            {
                "id": row.pk,
                "project_code": row.project_code,
                "project_name": row.project_name,
                "customer_name": row.customer.customer_name,
                "pm_name": row.pm.name if row.pm_id else "",
                "status": row.status,
                "version": row.version,
            }
            for row in rows.order_by("-pk")[data["offset"] : data["offset"] + data["limit"]]
        ],
    }


@transaction.atomic
def subproject_inheritance(actor, parent_id):
    from .use_cases.pmo_initiation import (
        pmo_initiation_allowed,
        require_subproject_assignment_scope,
        selected_pm,
    )
    from .use_cases.quotation_amendment_queries import current_quote
    from .use_cases.quotation_queries import quotation_project

    person = subproject_creator(actor)
    parent = parent_for_inheritance(parent_id)
    pmo_allowed = pmo_initiation_allowed(actor)
    require_subproject_parent(parent, person_id=person.pk, pmo_entry=pmo_allowed)
    result = {
        **inheritance(parent),
        "flow_revision": new_flow_revision(),
        "quotation": None,
        "default_pm_id": None,
    }
    if pmo_allowed and parent.pm_id:
        try:
            selected_pm(parent.pm_id)
            require_subproject_assignment_scope(actor, parent.pm_id)
        except (Http404, HttpError, PermissionDenied):
            pass
        else:
            result["default_pm_id"] = parent.pm_id
    try:
        quotation_project(actor, parent.pk)
    except (Http404, PermissionDenied):
        pass
    else:
        quote = current_quote(parent)
        if quote and quote.status == "SUCCEEDED":
            result["quotation"] = {
                "pricing_method": quote.pricing_method,
                "unit_price": str(quote.unit_price),
                "currency": quote.currency,
            }
    return result


def subproject_field_options(actor, kind, *, search="", offset=0, limit=20):
    subproject_creator(actor)
    data = validated(SubprojectParentQuery, dict(search=search, offset=offset, limit=limit))
    if kind == "people":
        from .use_cases.application_people import eligible_people

        rows = (
            eligible_people()
            .filter(Q(name__icontains=data["search"]) | Q(employee_no__icontains=data["search"]))
            .order_by("person_id")
        )
        label = lambda row: f"{row.name} · {row.employee_no}"  # noqa: E731
    elif kind == "customers":
        rows = (
            Customer.objects.filter(status="ACTIVE")
            .exclude(project_prefix="")
            .filter(customer_name__icontains=data["search"])
            .order_by("customer_id")
        )
        label = lambda row: f"{row.customer_code} · {row.customer_name}"  # noqa: E731
    else:
        raise HttpError(422, "不支持的子项目选项类型")
    return {
        "count": rows.count(),
        "items": [
            {"id": row.pk, "label": label(row)}
            for row in rows[data["offset"] : data["offset"] + data["limit"]]
        ],
    }
