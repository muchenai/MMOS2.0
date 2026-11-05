"""Customer contacts and project selections, with explicit record-level authorization."""

import hashlib
import json
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    business_has_permission,
    business_permission_scope,
    business_permissions_enabled,
    project_authorization_summary,
    project_has_permission,
    project_permission_scope,
    user_display_names,
)
from modules.organization.services import lock_structure_mutation

from ..customer_contacts_schemas import (
    CustomerContactCreate,
    CustomerContactUpdate,
    CustomerVisitCreate,
    CustomerVisitUpdate,
    ProjectCustomerFields,
    ProjectCustomerUpdate,
)
from ..models import Customer, Project
from ..models.customer_contacts import (
    ApplicationCustomerContactReference,
    CustomerContact,
    CustomerContactCommand,
    CustomerContactVisit,
    CustomerContactVisitHistory,
    ProjectCustomerContact,
    ProjectCustomerHistory,
    ProjectCustomerProfile,
)
from .access import project_operation, visible_projects
from .project_read_authorization import ProjectReadAuthorization

ROLES = ("customer_poc", "customer_pm", "resource_bp")
VISIT_FIELDS = ("visit_date", "content", "next_visit_ddl", "open_issues", "remarks")


def _actor(actor):
    fresh = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    ).first()
    if fresh is None:
        raise PermissionDenied
    return fresh


def _scope(actor, operation):
    evaluate = (
        business_permission_scope if business_permissions_enabled() else project_permission_scope
    )
    return evaluate(actor, "annotation." + operation)


def _allowed(actor, operation, owner):
    evaluate = business_has_permission if business_permissions_enabled() else project_has_permission
    return evaluate(actor, "annotation." + operation, owner_person_id=owner)


def _audit(actor, operation, object_id=0, *, before=None, after=None, reason=""):
    record_business_operation(
        actor=actor,
        action="customer_contacts." + operation,
        object_type="customer_contacts",
        object_id=object_id,
        before=before,
        after=after,
        reason=reason,
    )


def _audited(function):
    """Persist refusal outside the write transaction, without recording visit content."""

    @wraps(function)
    def wrapped(actor, *args, **kwargs):
        actor = _actor(actor)
        try:
            return function(actor, *args, **kwargs)
        except Exception as error:
            _audit(
                actor,
                "denied" if isinstance(error, PermissionDenied) else "failed",
                after={"operation": function.__name__},
                reason=type(error).__name__,
            )
            raise

    return wrapped


def _page(offset, limit):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效")


def customer_contact_capabilities(actor):
    actor = _actor(actor)
    scopes = project_authorization_summary(actor, granular=business_permissions_enabled())["scopes"]
    view = scopes.get("annotation.view_customer_contacts") == "all"
    visits = scopes.get("annotation.view_customer_visits") == "all"
    return {
        "can_view_all": view,
        "can_manage": view and scopes.get("annotation.manage_customer_contacts") == "all",
        "can_view_visits": visits,
        "can_manage_visits": visits and scopes.get("annotation.manage_customer_visits") == "all",
        "can_manage_project_customers_all": scopes.get("annotation.manage_project_customers")
        == "all",
    }


def _require(actor, capability):
    if not customer_contact_capabilities(actor)[capability]:
        raise PermissionDenied


def _projects(actor):
    try:
        return visible_projects(actor)
    except PermissionDenied:
        return Project.objects.none()


def _contacts(actor):
    rows = CustomerContact.objects.select_related("customer")
    if _scope(actor, "view_customer_contacts") == "all":
        return rows
    person_id = active_person_id(actor)
    if not person_id:
        return rows.none()
    return rows.filter(
        pk__in=ProjectCustomerContact.objects.filter(
            project__in=_projects(actor).filter(pm_id=person_id)
        ).values("contact_id")
    )


def _contact_project_scope(actor, *, capabilities):
    # This is the same thin customer-domain scope as the customer project tab.
    if capabilities["can_manage_project_customers_all"]:
        return Project.objects.filter(is_legacy=False)
    return _projects(actor)


def _contact_summaries(actor, contact_ids, *, capabilities):
    summaries = {
        pk: {"project_count": 0, "project_roles": [], "last_visit_date": None} for pk in contact_ids
    }
    if not summaries:
        return summaries
    projects, roles = {}, {}
    for contact_id, project_id, role in ProjectCustomerContact.objects.filter(
        contact_id__in=summaries,
        project__in=_contact_project_scope(actor, capabilities=capabilities),
    ).values_list("contact_id", "project_id", "role"):
        projects.setdefault(contact_id, set()).add(project_id)
        roles.setdefault(contact_id, set()).add(role)
    for pk, summary in summaries.items():
        summary["project_count"] = len(projects.get(pk, ()))
        summary["project_roles"] = [role for role in ROLES if role in roles.get(pk, ())]
    if capabilities["can_view_visits"]:
        for row in (
            CustomerContactVisit.objects.filter(contact_id__in=summaries)
            .values("contact_id")
            .annotate(last_visit_date=Max("visit_date"))
        ):
            summaries[row["contact_id"]]["last_visit_date"] = row["last_visit_date"]
    return summaries


def _contact_out(actor, contact, *, capabilities=None, summary=None):
    capabilities = capabilities or customer_contact_capabilities(actor)
    if summary is None:
        summary = _contact_summaries(actor, [contact.pk], capabilities=capabilities)[contact.pk]
    return {
        "id": contact.pk,
        "customer_id": contact.customer_id,
        "customer_name": contact.customer.customer_name,
        "name": contact.name,
        "version": contact.version,
        "can_edit": capabilities["can_manage"],
        "can_view_visits": capabilities["can_view_visits"],
        **summary,
    }


@_audited
def customer_contacts(actor, *, customer_id=None, search="", offset=0, limit=20):
    _page(offset, limit)
    rows = _contacts(actor)
    if customer_id is not None:
        rows = rows.filter(customer_id=customer_id)
    if search.strip():
        rows = rows.filter(name__icontains=search.strip())
    capabilities = customer_contact_capabilities(actor)
    page = list(rows.order_by("pk")[offset : offset + limit])
    summaries = _contact_summaries(actor, [row.pk for row in page], capabilities=capabilities)
    _audit(actor, "read", after={"operation": "contacts"})
    return {
        "count": rows.count(),
        "items": [
            _contact_out(actor, row, capabilities=capabilities, summary=summaries[row.pk])
            for row in page
        ],
    }


@_audited
def customer_contact_detail(actor, contact_id):
    row = get_object_or_404(_contacts(actor), pk=contact_id)
    _audit(actor, "read", row.pk, after={"operation": "detail"})
    return _contact_out(actor, row)


def _name(value):
    value = value.strip()
    if not value:
        raise HttpError(422, "联系人姓名不能为空")
    return value


def _command(actor, operation, payload):
    key = payload["idempotency_key"].strip()
    if not key:
        raise HttpError(422, "幂等键不能为空")
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, cls=DjangoJSONEncoder, ensure_ascii=False).encode()
    ).hexdigest()
    existing = CustomerContactCommand.objects.filter(
        actor=actor, operation=operation, idempotency_key=key
    ).first()
    if existing and existing.request_hash != digest:
        raise HttpError(409, "同一幂等键不能用于不同内容")
    return existing, dict(
        actor=actor, operation=operation, idempotency_key=key, request_hash=digest
    )


@_audited
@transaction.atomic
def create_customer_contact(actor, data):
    lock_structure_mutation()
    _require(actor, "can_manage")
    payload = validated(CustomerContactCreate, data)
    payload["name"] = _name(payload["name"])
    existing, command = _command(actor, "contact_create", payload)
    if existing:
        _audit(actor, "replayed", existing.result_id, after={"operation": "contact_create"})
        return _contact_out(actor, CustomerContact.objects.get(pk=existing.result_id))
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=payload["customer_id"])
    if CustomerContact.objects.filter(customer=customer, name=payload["name"]).exists():
        raise HttpError(409, "该客户已存在同名联系人")
    contact = CustomerContact.objects.create(customer=customer, name=payload["name"])
    CustomerContactCommand.objects.create(**command, result_id=contact.pk)
    _audit(actor, "created", contact.pk, after={"customer_id": customer.pk, "name": contact.name})
    return _contact_out(actor, contact)


@_audited
@transaction.atomic
def update_customer_contact(actor, contact_id, data):
    lock_structure_mutation()
    _require(actor, "can_manage")
    payload = validated(CustomerContactUpdate, data)
    contact = get_object_or_404(CustomerContact.objects.select_for_update(), pk=contact_id)
    name = _name(payload["name"])
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=payload["customer_id"])
    if contact.name == name and contact.customer_id == customer.pk:
        _audit(actor, "unchanged", contact.pk, after={"operation": "contact_update"})
        return _contact_out(actor, contact)
    if contact.version != payload["version"]:
        raise HttpError(409, "联系人已更新，请刷新后重试")
    if contact.customer_id != customer.pk and (
        contact.visits.exists()
        or contact.project_roles.exists()
        or contact.application_references.exists()
        or contact.project_history.exists()
    ):
        raise HttpError(409, "联系人已有业务引用，不能更换所属客户")
    if CustomerContact.objects.filter(customer=customer, name=name).exclude(pk=contact.pk).exists():
        raise HttpError(409, "该客户已存在同名联系人")
    before = {"customer_id": contact.customer_id, "name": contact.name, "version": contact.version}
    contact.customer = customer
    contact.name = name
    contact.version += 1
    contact.save(update_fields=["customer", "name", "version", "updated_at"])
    _audit(
        actor,
        "updated",
        contact.pk,
        before=before,
        after={
            "customer_id": contact.customer_id,
            "name": contact.name,
            "version": contact.version,
        },
    )
    return _contact_out(actor, contact)


@_audited
def customer_contact_projects(actor, contact_id, *, offset=0, limit=20):
    _page(offset, limit)
    contact = get_object_or_404(_contacts(actor), pk=contact_id)
    rows = (
        _contact_project_scope(actor, capabilities=customer_contact_capabilities(actor))
        .filter(customer_contacts__contact=contact)
        .distinct()
        .order_by("pk")
    )
    items = []
    for project in rows[offset : offset + limit]:
        items.append(
            {
                "project_id": project.pk,
                "project_code": project.project_code,
                "project_name": project.project_name,
                "roles": list(
                    project.customer_contacts.filter(contact=contact)
                    .order_by("role")
                    .values_list("role", flat=True)
                ),
            }
        )
    _audit(actor, "read", contact_id, after={"operation": "contact_projects"})
    return {"count": rows.count(), "items": items}


def _edit_project(actor, project, *, authorization=None):
    authorization = authorization or ProjectReadAuthorization(actor)
    if authorization.scopes.get("annotation.manage_project_customers") == "all":
        return True
    if not authorization.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    ):
        return False
    person_id = authorization.person_id
    if person_id and person_id == project.pm_id:
        operation = "edit_project_basics" if authorization.granular else "change_project"
        return authorization.has_permission(
            actor, "annotation." + operation, owner_person_id=project.pm_id
        )
    return project_operation(actor, project, "edit_project_basics", authorization=authorization)


def _customer_project(actor, project_id, *, write=False):
    project = get_object_or_404(Project.objects.filter(is_legacy=False), pk=project_id)
    if write:
        if not _edit_project(actor, project):
            raise PermissionDenied
    elif _scope(actor, "manage_project_customers") != "all" and not _allowed(
        actor, "view_project", project.pm_id
    ):
        raise PermissionDenied
    return project


def validate_application_customer_fields(actor, customer_id, snapshot):
    """Caller authorizes its application and holds the structure lock for writes."""
    _actor(actor)
    fields = {
        key: snapshot[key]
        for key in ("customer_type", *(role + "_ids" for role in ROLES))
        if key in snapshot
    }
    payload = validated(ProjectCustomerFields, fields)
    ids = set()
    for role in ROLES:
        payload[role + "_ids"] = sorted(set(payload[role + "_ids"]))
        ids.update(payload[role + "_ids"])
    contacts = {row.pk: row for row in CustomerContact.objects.filter(pk__in=ids)}
    if set(contacts) != ids or any(row.customer_id != customer_id for row in contacts.values()):
        raise HttpError(422, "联系人不存在或不属于当前客户，请移除或重新选择")
    for role in ROLES:
        payload[role] = [{"id": pk, "name": contacts[pk].name} for pk in payload[role + "_ids"]]
    return payload


def sync_application_customer_references(application, snapshot):
    """Keep saved references even after a later draft edit removes the selection."""
    ids = {pk for role in ROLES for pk in snapshot.get(role + "_ids", [])}
    ApplicationCustomerContactReference.objects.bulk_create(
        [ApplicationCustomerContactReference(application=application, contact_id=pk) for pk in ids],
        ignore_conflicts=True,
    )


def prepare_project_customer_projections(projects):
    projects = list(projects)
    profiles = {
        row.project_id: row for row in ProjectCustomerProfile.objects.filter(project__in=projects)
    }
    assignments = {}
    for row in (
        ProjectCustomerContact.objects.filter(project__in=projects)
        .select_related("contact")
        .order_by("contact_id")
    ):
        assignments.setdefault(row.project_id, []).append(row)
    for project in projects:
        project._customer_profile_cache = profiles.get(project.pk)
        project._customer_projection_cache = _projection(
            profiles.get(project.pk), assignments.get(project.pk, [])
        )
    return projects


def _projection(profile, assignments):
    result = {"customer_type": profile.customer_type if profile else None}
    for role in ROLES:
        result[role] = [
            {"id": row.contact_id, "name": row.contact.name}
            for row in assignments
            if row.role == role
        ]
        result[role + "_ids"] = [row["id"] for row in result[role]]
    return result


def project_customer_projection(project):
    if not hasattr(project, "_customer_projection_cache"):
        prepare_project_customer_projections([project])
    return project._customer_projection_cache


def _history(actor, project, before, after):
    history = ProjectCustomerHistory.objects.create(
        project=project,
        before=before,
        after=after,
        actor=actor,
        actor_name=user_display_names([actor.pk])[actor.pk],
    )
    history.contacts.set(
        {
            pk
            for snapshot in (before, after)
            for role in ROLES
            for pk in snapshot.get(role + "_ids", [])
        }
    )
    return history


def _write_roles(project, fields):
    ProjectCustomerContact.objects.filter(project=project).delete()
    ProjectCustomerContact.objects.bulk_create(
        [
            ProjectCustomerContact(project=project, role=role, contact_id=pk)
            for role in ROLES
            for pk in fields[role + "_ids"]
        ]
    )
    if hasattr(project, "_customer_projection_cache"):
        del project._customer_projection_cache


@transaction.atomic
def initialize_project_customer_information(actor, project, application):
    lock_structure_mutation()
    Project.objects.select_for_update().get(pk=project.pk)
    if ProjectCustomerProfile.objects.filter(project=project).exists():
        return
    fields = validate_application_customer_fields(actor, project.customer_id, application.snapshot)
    before = project_customer_projection(project)
    ProjectCustomerProfile.objects.create(project=project, customer_type=fields["customer_type"])
    _write_roles(project, fields)
    sync_application_customer_references(application, fields)
    application.snapshot = {**application.snapshot, **fields}
    application.save(update_fields=["snapshot", "updated_at"])
    if before != fields:
        _history(actor, project, before, fields)
    _audit(actor, "project_initialized", project.pk, after={"project_id": project.pk, "version": 1})


def _project_out(actor, project, *, authorization=None):
    projection = project_customer_projection(project)
    profile = project._customer_profile_cache
    return {
        "project_id": project.pk,
        "version": profile.version if profile else 0,
        **projection,
        "can_edit": _edit_project(actor, project, authorization=authorization),
    }


@_audited
def project_customer_information(actor, project_id):
    project = _customer_project(actor, project_id)
    _audit(actor, "read", project.pk, after={"operation": "project_information"})
    return _project_out(actor, project)


@_audited
@transaction.atomic
def update_project_customer_information(actor, project_id, data):
    lock_structure_mutation()
    project = _customer_project(actor, project_id, write=True)
    Project.objects.select_for_update().get(pk=project.pk)
    payload = validated(ProjectCustomerUpdate, data)
    profile = ProjectCustomerProfile.objects.filter(project=project).first()
    version = profile.version if profile else 0
    before = project_customer_projection(project)
    changes = {key: payload[key] for key in data if key != "version"}
    after = validate_application_customer_fields(actor, project.customer_id, {**before, **changes})
    if before == after and profile:
        _audit(actor, "unchanged", project.pk, after={"operation": "project_update"})
        return _project_out(actor, project)
    if version != payload["version"]:
        raise HttpError(409, "项目客户信息已更新，请刷新后重试")
    if profile is None:
        profile = ProjectCustomerProfile(project=project, version=0)
    profile.customer_type = after["customer_type"]
    profile.version += 1
    profile.save()
    _write_roles(project, after)
    if before != after:
        _history(actor, project, before, after)
    _audit(
        actor,
        "project_updated",
        project.pk,
        before={"project_id": project.pk, "version": version},
        after={"project_id": project.pk, "version": profile.version},
    )
    return _project_out(actor, project)


@_audited
def project_customer_history(actor, project_id, *, offset=0, limit=20):
    _page(offset, limit)
    project = _customer_project(actor, project_id)
    rows = ProjectCustomerHistory.objects.filter(project=project).order_by("-pk")
    _audit(actor, "read", project.pk, after={"operation": "project_history"})
    return {"count": rows.count(), "items": list(rows[offset : offset + limit])}


@_audited
def customer_projects(actor, *, customer_id, search="", offset=0, limit=20):
    _page(offset, limit)
    authorization = ProjectReadAuthorization(actor)
    rows = (
        Project.objects.filter(is_legacy=False)
        if authorization.scopes.get("annotation.manage_project_customers") == "all"
        else _projects(actor)
    )
    rows = rows.filter(customer_id=customer_id)
    _audit(actor, "read", customer_id, after={"operation": "customer_projects"})
    if search.strip():
        rows = rows.filter(
            Q(project_name__icontains=search.strip()) | Q(project_code__icontains=search.strip())
        )
    return {
        "count": rows.count(),
        "items": [
            {
                **_project_out(actor, project, authorization=authorization),
                "project_code": project.project_code,
                "project_name": project.project_name,
            }
            for project in prepare_project_customer_projections(
                rows.order_by("pk")[offset : offset + limit]
            )
        ],
    }


@_audited
def customer_contact_options(
    actor, *, customer_id, application_id=None, project_id=None, search="", offset=0, limit=20
):
    from ..flow_revision import editable_application_states
    from ..subproject_queries import subproject_creator
    from .applications import _application_for_actor, _pm_person, require_application_operation
    from .pmo_initiation import pmo_initiation_allowed, require_pmo_initiator

    _page(offset, limit)
    if application_id is not None and project_id is not None:
        raise HttpError(422, "只允许一个编辑上下文")
    if application_id is not None:
        application = _application_for_actor(actor, application_id)
        require_application_operation(actor, application, "edit_application")
        if application.actor_id != actor.pk:
            raise PermissionDenied
        editable = editable_application_states(application)
        if application.project_type == "SUBPROJECT":
            subproject_creator(actor, flow_revision=application.flow_revision)
            editable = {"EDITING", "RETURNED", "WITHDRAWN"}
        if application.details.get("initiation_entry") == "PMO":
            require_pmo_initiator(actor)
        if application.status not in editable or application.project_id:
            raise HttpError(409, "当前申请不可编辑")
    elif project_id is not None:
        project = _customer_project(actor, project_id, write=True)
        if project.customer_id != customer_id:
            raise HttpError(422, "候选客户与项目不一致")
    else:
        if not pmo_initiation_allowed(actor):
            try:
                _pm_person(actor)
            except PermissionDenied:
                subproject_creator(actor)
    get_object_or_404(Customer, pk=customer_id)
    rows = CustomerContact.objects.filter(customer_id=customer_id)
    if search.strip():
        rows = rows.filter(name__icontains=search.strip())
    _audit(actor, "read", customer_id, after={"operation": "options"})
    return {
        "count": rows.count(),
        "items": list(rows.order_by("pk").values("id", "name")[offset : offset + limit]),
    }


def _visit_snapshot(visit):
    return {
        field: getattr(visit, field).isoformat() if field == "visit_date" else getattr(visit, field)
        for field in VISIT_FIELDS
    }


def _visit_out(visit, *, names=None):
    names = names or user_display_names([visit.created_by_id])
    return {
        "id": visit.pk,
        "contact_id": visit.contact_id,
        "version": visit.version,
        **_visit_snapshot(visit),
        "actor_name": names[visit.created_by_id],
        "created_at": visit.created_at,
        "updated_at": visit.updated_at,
    }


def _visit_payload(schema, data):
    payload = validated(schema, data)
    payload["content"] = payload["content"].strip()
    if not payload["content"]:
        raise HttpError(422, "当次拜访记录不能为空")
    return payload


@_audited
def customer_visits(actor, contact_id, *, offset=0, limit=20):
    _require(actor, "can_view_visits")
    _page(offset, limit)
    get_object_or_404(CustomerContact, pk=contact_id)
    rows = CustomerContactVisit.objects.filter(contact_id=contact_id).order_by("-visit_date", "-pk")
    _audit(actor, "read", contact_id, after={"operation": "visits"})
    page = list(rows[offset : offset + limit])
    names = user_display_names(row.created_by_id for row in page)
    return {
        "count": rows.count(),
        "items": [_visit_out(row, names=names) for row in page],
    }


@_audited
def customer_visit_summary(actor, contact_id):
    _require(actor, "can_view_visits")
    get_object_or_404(CustomerContact, pk=contact_id)
    _audit(actor, "read", contact_id, after={"operation": "visit_summary"})
    return CustomerContactVisit.objects.filter(contact_id=contact_id).aggregate(
        last_visit_date=Max("visit_date")
    )


@_audited
@transaction.atomic
def create_customer_visit(actor, contact_id, data):
    lock_structure_mutation()
    _require(actor, "can_manage_visits")
    payload = _visit_payload(CustomerVisitCreate, data)
    existing, command = _command(actor, "visit_create", {**payload, "contact_id": contact_id})
    if existing:
        _audit(actor, "replayed", existing.result_id, after={"operation": "visit_create"})
        return _visit_out(CustomerContactVisit.objects.get(pk=existing.result_id))
    contact = get_object_or_404(CustomerContact.objects.select_for_update(), pk=contact_id)
    visit = CustomerContactVisit.objects.create(
        contact=contact, created_by=actor, **{field: payload[field] for field in VISIT_FIELDS}
    )
    CustomerContactCommand.objects.create(**command, result_id=visit.pk)
    _audit(actor, "visit_created", visit.pk, after={"contact_id": contact.pk, "version": 1})
    return _visit_out(visit)


@_audited
@transaction.atomic
def update_customer_visit(actor, visit_id, data):
    lock_structure_mutation()
    _require(actor, "can_manage_visits")
    payload = _visit_payload(CustomerVisitUpdate, data)
    visit = get_object_or_404(CustomerContactVisit.objects.select_for_update(), pk=visit_id)
    before = _visit_snapshot(visit)
    after = {
        field: payload[field].isoformat() if field == "visit_date" else payload[field]
        for field in VISIT_FIELDS
    }
    if before == after:
        _audit(actor, "unchanged", visit.pk, after={"operation": "visit_update"})
        return _visit_out(visit)
    if visit.version != payload["version"]:
        raise HttpError(409, "拜访记录已更新，请刷新后重试")
    for field in VISIT_FIELDS:
        setattr(visit, field, payload[field])
    visit.version += 1
    visit.save(update_fields=[*VISIT_FIELDS, "version", "updated_at"])
    CustomerContactVisitHistory.objects.create(
        visit=visit,
        before=before,
        after=after,
        actor=actor,
        actor_name=user_display_names([actor.pk])[actor.pk],
    )
    _audit(
        actor,
        "visit_updated",
        visit.pk,
        before={"contact_id": visit.contact_id, "version": payload["version"]},
        after={"contact_id": visit.contact_id, "version": visit.version},
    )
    return _visit_out(visit)


@_audited
def customer_visit_history(actor, visit_id, *, offset=0, limit=20):
    _require(actor, "can_view_visits")
    _page(offset, limit)
    visit = get_object_or_404(CustomerContactVisit, pk=visit_id)
    rows = visit.history.order_by("-pk")
    _audit(actor, "read", visit.pk, after={"operation": "visit_history"})
    return {"count": rows.count(), "items": list(rows[offset : offset + limit])}
