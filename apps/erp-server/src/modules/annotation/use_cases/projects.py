from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.business import validated
from modules.audit.services import business_operations_for_object, record_business_operation
from modules.iam.services import project_has_permission
from modules.organization.services import lock_structure_mutation

from ..models import AcceptanceBatch, ProjectStatusHistory
from ..project_status import ProjectStatus
from ..schemas import ProjectUpdate, ReassignInput, VoidInput
from .access import (
    check_dates,
    check_url,
    check_version,
    filter_project_list_search,
    manages_projects,
    project_for_actor,
    project_result,
    project_snapshot,
    require_pmo,
    visible_projects,
)
from .application_people import role_snapshots
from .creation import valid_pm
from .delivery import annotated_progress, finance_project_filter
from .overview import PROJECT_STAGES
from .preflight import downstream_blockers
from .status import transition_project_status


def projects(
    actor,
    *,
    search="",
    status=None,
    stage=None,
    customer_id=None,
    pm_id=None,
    risk_level=None,
    confidentiality_level=None,
    date_from=None,
    date_to=None,
    pending_acceptance=False,
    invoice_status=None,
    receipt_status=None,
    overdue_only=False,
    offset=0,
    limit=50,
):
    if date_from and date_to and date_from > date_to:
        raise HttpError(422, "日期区间的开始日期不能晚于结束日期")
    rows = annotated_progress(visible_projects(actor))
    if pending_acceptance:
        rows = rows.filter(
            pk__in=AcceptanceBatch.objects.filter(
                status__in=["SUBMITTED", "INTERNAL_APPROVED", "NEEDS_CHANGES"]
            ).values("project_id")
        )
    if invoice_status or receipt_status or overdue_only:
        rows = rows.filter(finance_project_filter(actor))
    from django.db.models import F

    if invoice_status == "UNINVOICED":
        rows = rows.filter(settlement_declared__gt=0, settlement_invoiced=0)
    elif invoice_status == "PARTIAL":
        rows = rows.filter(
            settlement_invoiced__gt=0, settlement_invoiced__lt=F("settlement_declared")
        )
    elif invoice_status == "INVOICED":
        rows = rows.filter(
            settlement_declared__gt=0, settlement_invoiced__gte=F("settlement_declared")
        )
    elif invoice_status is not None:
        raise HttpError(422, "开票进度筛选不合法")
    if receipt_status == "UNPAID":
        rows = rows.filter(settlement_invoiced__gt=0, settlement_received=0)
    elif receipt_status == "PARTIAL":
        rows = rows.filter(
            settlement_received__gt=0, settlement_received__lt=F("settlement_invoiced")
        )
    elif receipt_status == "PAID":
        rows = rows.filter(
            settlement_invoiced__gt=0, settlement_received__gte=F("settlement_invoiced")
        )
    elif receipt_status is not None:
        raise HttpError(422, "回款进度筛选不合法")
    if overdue_only:
        rows = rows.filter(settlement_overdue_due__gt=F("settlement_overdue_paid"))
    rows = filter_project_list_search(rows, search)
    if status is not None:
        rows = rows.filter(status=status)
    if stage is not None:
        rows = rows.filter(status__in=PROJECT_STAGES[stage])
    if customer_id is not None:
        rows = rows.filter(customer_id=customer_id)
    if pm_id is not None:
        rows = rows.filter(pm_id=pm_id)
    if risk_level:
        rows = rows.filter(risk_level=risk_level)
    if confidentiality_level:
        rows = rows.filter(confidentiality_level=confidentiality_level)
    if date_from or date_to:
        rows = rows.exclude(started_on__isnull=True)
        if date_to:
            rows = rows.filter(started_on__lte=date_to)
        if date_from:
            rows = rows.filter(Q(ended_on__gte=date_from) | Q(ended_on__isnull=True))
    rows = rows.select_related(
        "customer", "requirement", "pm", "parent", "pa", "qa_lead", "deputy_pm", "mentor_pm"
    )
    count = rows.count()
    page = list(rows.order_by("-project_id")[offset : offset + limit])
    # Scope history to the already-authorized page, with one query rather than one per row.
    histories = {project.pk: [] for project in page}
    for history in (
        ProjectStatusHistory.objects.filter(project_id__in=histories)
        .order_by("history_id")
        .values("project_id", "history_id", "from_status", "to_status")
    ):
        histories[history.pop("project_id")].append(history)
    return {
        "count": count,
        "items": [{**project_result(actor, p), "stage_history": histories[p.pk]} for p in page],
    }


def project_filter_options(actor, kind, *, search="", offset=0, limit=50):
    rows = visible_projects(actor)
    if kind == "customer":
        field, label_field = "customer_id", "customer__customer_name"
    elif kind == "pm":
        field, label_field = "pm_id", "pm__name"
        rows = rows.exclude(pm_id__isnull=True)
    elif kind == "risk":
        field = label_field = "risk_level"
        rows = rows.exclude(risk_level__isnull=True).exclude(risk_level="")
    else:
        field = label_field = "confidentiality_level"
        rows = rows.exclude(confidentiality_level="")
    term = search.strip()
    if term:
        rows = rows.filter(**{f"{label_field}__icontains": term})
    choices = rows.order_by().values(field, label_field).distinct().order_by(label_field, field)
    return {
        "count": choices.count(),
        "items": [
            {"value": str(row[field]), "label": row[label_field]}
            for row in choices[offset : offset + limit]
        ],
    }


def project_detail(actor, project_id):
    return project_result(actor, project_for_actor(actor, project_id))


def project_history(actor, project_id):
    from modules.hr.services import person_display_names
    from modules.iam.services import attach_user_names, user_display_names

    project = project_for_actor(actor, project_id)
    application = project.initiation
    snapshot = dict(application.snapshot)
    operations = list(
        business_operations_for_object(actor=actor, object_type="project", object_id=project.pk)
    )
    statuses = list(project.status_history.order_by("history_id"))
    reviews = [dict(row) for row in application.details.get("review_history", [])]
    names = user_display_names(
        [application.actor_id]
        + [row.actor_id for row in operations]
        + [row.changed_by_id for row in statuses]
        + [row.get("reviewer_id") for row in reviews]
    )
    attach_user_names(operations, names=names)
    attach_user_names(statuses, id_field="changed_by_id", name_field="changed_by_name", names=names)
    attach_user_names(reviews, id_field="reviewer_id", name_field="reviewer_name", names=names)
    person_ids = [snapshot.get("pm_id")]
    for operation in operations:
        person_ids.extend([operation.before.get("pm_id"), operation.after.get("pm_id")])
    people = person_display_names(person_ids)
    if not snapshot.get("pm_name"):
        snapshot["pm_name"] = people.get(snapshot.get("pm_id"), "姓名未维护")
    for operation in operations:
        for field in ("before", "after"):
            values = dict(getattr(operation, field))
            if values.get("pm_id") is not None:
                values["pm_name"] = people.get(values["pm_id"], "姓名未维护")
            setattr(operation, field, values)
    if not manages_projects(actor):
        snapshot["parent_id"] = None
        for operation in operations:
            operation.before = {k: v for k, v in operation.before.items() if k != "parent_id"}
            operation.after = {k: v for k, v in operation.after.items() if k != "parent_id"}
    return {
        "application": {
            "id": application.pk,
            "actor_id": application.actor_id,
            "actor_name": names[application.actor_id],
            "created_at": application.created_at,
            "source": "ERP_WEB",
            "status": application.status,
            "version": application.version,
            "snapshot": snapshot,
            "reviews": reviews,
        },
        "statuses": statuses,
        "operations": operations,
    }


@transaction.atomic
def update_project(actor, project_id, data):
    lock_structure_mutation()
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    try:
        data = ProjectUpdate.model_validate(data).model_dump(exclude_unset=True)
    except ValidationError:
        raise HttpError(422, "字段值不合法") from None
    version = data.pop("version")
    if not data:
        raise HttpError(422, "至少修改一个字段")
    check_version(project, version)
    role_snapshots({key: value for key, value in data.items() if getattr(project, key) != value})
    check_dates(data.get("started_on", project.started_on), data.get("ended_on", project.ended_on))
    check_url(data.get("management_document_url", ""))
    before = project_snapshot(project)
    for key, value in data.items():
        setattr(project, key, value)
    project.version += 1
    project.save()
    record_business_operation(
        actor=actor,
        action="project.updated",
        object_type="project",
        object_id=project.pk,
        before=before,
        after=project_snapshot(project),
    )
    return project_result(actor, project)


@transaction.atomic
def reassign_project(actor, project_id, data):
    lock_structure_mutation()
    require_pmo(actor)
    data = validated(ReassignInput, data)
    pm = valid_pm(data["pm_id"])
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    check_version(project, data["version"])
    if project.pm_id == pm.pk:
        raise HttpError(422, "新 PM 与当前 PM 相同")
    before = {"pm_id": project.pm_id, "version": project.version}
    project.pm = pm
    project.version += 1
    project.save()
    record_business_operation(
        actor=actor,
        action="project.reassigned",
        object_type="project",
        object_id=project.pk,
        before=before,
        after={"pm_id": pm.pk, "version": project.version},
        reason=data["reason"],
    )
    return project_result(actor, project)


@transaction.atomic
def void_project(actor, project_id, data):
    lock_structure_mutation()
    require_pmo(actor)
    data = validated(VoidInput, data)
    project = project_for_actor(actor, project_id, lock=True)
    if not project_has_permission(
        actor, "annotation.change_project", owner_person_id=project.pm_id
    ):
        raise PermissionDenied
    check_version(project, data["version"])
    if project.status != ProjectStatus.WAITING_TRIAL:
        raise HttpError(409, "仅待试标项目可以作废")
    if project.children.exclude(status=ProjectStatus.VOIDED).exists():
        raise HttpError(409, "存在有效子项目，不能作废")
    if downstream_blockers(project):
        raise HttpError(409, "存在下游业务或未回填的历史关联；请执行 project_v1_preflight 检查")
    transition_project_status(
        actor,
        project,
        to_status=ProjectStatus.VOIDED,
        expected_version=data["version"],
        reason=data["reason"],
        action="project.voided",
    )
    return project_result(actor, project)
