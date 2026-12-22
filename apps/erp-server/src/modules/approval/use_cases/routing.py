"""Fixed single-step routing. Structure lock serializes authorization and routing writes."""

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import UserPersonLink
from modules.iam.services import (
    application_has_permission,
    business_permissions_enabled,
    project_has_permission,
    project_reviewer_eligible,
    routing_identity_ready,
)
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import (
    ApprovalTask,
    ProjectApprovalPolicy,
    ProjectApprovalPolicyVersion,
    ProjectTaskAssignment,
)

TYPES = ("ORDINARY", "SUBPROJECT")


def require_admin(actor, operation="configure_project_approval"):
    from modules.iam.services import business_has_permission

    if not (
        business_has_permission(actor, "approval." + operation)
        if business_permissions_enabled()
        else project_has_permission(actor, "approval." + operation)
    ):
        raise PermissionDenied


def _sources(data):
    return {
        "person_ids": sorted(set(data["person_ids"])),
        "departments": sorted(
            [
                dict(id=row["id"], include_descendants=row.get("include_descendants", False))
                for row in data["departments"]
            ],
            key=lambda row: row["id"],
        ),
    }


def _departments(source):
    ids = {source["id"]}
    if source["include_descendants"]:
        while True:
            expanded = ids | set(
                Organization.objects.filter(parent_id__in=ids, status="ACTIVE").values_list(
                    "pk", flat=True
                )
            )
            if expanded == ids:
                break
            ids = expanded
    return ids


def _members(source):
    if not Organization.objects.filter(pk=source["id"], status="ACTIVE").exists():
        return set()
    today = timezone.localdate()
    return set(
        EmploymentAssignment.objects.filter(
            organization_id__in=_departments(source),
            organization__status="ACTIVE",
            is_primary=True,
            status="ACTIVE",
            effective_from__lte=today,
        )
        .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=today))
        .values_list("person_id", flat=True)
    )


def _permissions(user, owner_id):
    if business_permissions_enabled():
        return {
            op: application_has_permission(
                user, "annotation." + op, owner_person_id=owner_id, assigned=True
            )
            for op in ("view_application", "approve_application", "return_application")
        }
    can = project_reviewer_eligible(user) and project_has_permission(
        user, "annotation.view_project", owner_person_id=owner_id
    )
    return dict.fromkeys(("view_application", "approve_application", "return_application"), can)


def resolve_candidates(
    sources,
    *,
    initiator_id=None,
    owner_id=None,
    permissions_resolver=None,
    authorization_cache=None,
    granular=None,
):
    from modules.iam.services import application_scope_allows, project_authorization_summaries

    granular = business_permissions_enabled() if granular is None else granular
    selected = {pid: [{"kind": "person", "id": pid}] for pid in sources["person_ids"]}
    departments = (
        {row.pk: row for row in Organization.objects.filter(status="ACTIVE")}
        if sources["departments"]
        else {}
    )
    children = {}
    for row in departments.values():
        children.setdefault(row.parent_id, []).append(row.pk)
    expanded = []
    for source in sources["departments"]:
        if source["id"] not in departments:
            raise HttpError(422, "部门不存在或已停用")
        ids = {source["id"]}
        frontier = list(ids)
        while frontier and source["include_descendants"]:
            for child in children.get(frontier.pop(), []):
                if child not in ids:
                    ids.add(child)
                    frontier.append(child)
        expanded.append((source, ids))
    today = timezone.localdate()
    memberships = (
        list(
            EmploymentAssignment.objects.filter(
                organization_id__in=set().union(*(ids for _, ids in expanded)),
                is_primary=True,
                status="ACTIVE",
                effective_from__lte=today,
            )
            .filter(Q(effective_to__isnull=True) | Q(effective_to__gt=today))
            .values_list("person_id", "organization_id")
        )
        if expanded
        else []
    )
    for source, ids in expanded:
        for pid in {pid for pid, department in memberships if department in ids}:
            selected.setdefault(pid, []).append({"kind": "department", **source})
    people = Person.objects.in_bulk(selected)
    links = {
        link.person_id: link
        for link in UserPersonLink.objects.select_related("user").filter(person_id__in=selected)
    }
    summaries = project_authorization_summaries(
        [link.user for link in links.values()], granular=granular
    )
    if authorization_cache is not None:
        authorization_cache.update(summaries)
    rows = []
    for pid, origins in sorted(selected.items()):
        person = people.get(pid)
        link = links.get(pid)
        summary = summaries.get(link.user_id) if link else None
        reason = ""
        permissions = {}
        if person is None or not link or not summary["routing_subject"]["ready"]:
            reason = "员工、登录绑定或租户无效"
        elif link.user_id == initiator_id:
            reason = "提交人不能自审"
        else:
            if permissions_resolver is not None:
                permissions = permissions_resolver(link.user, owner_id)
            elif granular:
                permissions = {
                    op: application_scope_allows(
                        summary["application_context"],
                        "annotation." + op,
                        owner_person_id=owner_id,
                        assigned=True,
                    )
                    for op in ("view_application", "approve_application", "return_application")
                }
            else:
                scope = summary["scopes"].get("annotation.view_project", "none")
                own = summary["routing_subject"]["person_id"] == owner_id
                allowed = (
                    scope != "none"
                    if owner_id is None
                    else (
                        scope == "all"
                        or scope == "self"
                        and own
                        or scope == "all_except_self"
                        and not own
                    )
                )
                permissions = dict.fromkeys(
                    ("view_application", "approve_application", "return_application"),
                    summary["reviewer_eligible"] and allowed,
                )
            if not permissions["view_application"] or not (
                permissions["approve_application"] or permissions["return_application"]
            ):
                reason = "缺少当前申请查看或审批权限"
        for origin in origins:
            origin["name"] = (
                (person.name if person else "人员不存在")
                if origin["kind"] == "person"
                else departments[origin["id"]].organization_name
            )
        rows.append(
            {
                "person_id": pid,
                "user_id": link.user_id if link else None,
                "name": person.name if person else "人员不存在",
                "sources": origins,
                "eligible": not reason,
                "exclusion_reason": reason,
                "can_approve": not reason and permissions.get("approve_application", False),
                "can_return": not reason and permissions.get("return_application", False),
            }
        )
    return rows


def _assert_finishable(rows):
    if not any(row["eligible"] and row["can_approve"] for row in rows):
        raise HttpError(422, "没有可通过审批的有效候选人")


def _token(payload):
    return signing.dumps(payload, salt="project-routing-preview", compress=True)


def _verify(token, payload):
    try:
        saved = signing.loads(token, salt="project-routing-preview", max_age=900)
    except signing.BadSignature:
        raise HttpError(409, "预览已失效，请重新预览") from None
    if saved != payload:
        raise HttpError(409, "配置、身份或权限已变化，请重新预览")


def _policy_payload(project_type, data):
    if project_type not in TYPES:
        raise HttpError(422, "不支持的固定审批类型")
    policy = ProjectApprovalPolicy.objects.filter(project_type=project_type).first()
    if data["version"] != (policy.version if policy else 0):
        raise HttpError(409, "配置版本已更新")
    sources = _sources(data)
    rows = resolve_candidates(sources)
    if data["enabled"]:
        _assert_finishable(rows)
    return {
        "type": project_type,
        "version": data["version"],
        "enabled": data["enabled"],
        "sources": sources,
        "candidates": rows,
    }


def preview_project_routing(actor, project_type, data):
    require_admin(actor)
    payload = _policy_payload(project_type, data)
    return {"candidates": payload["candidates"], "preview_token": _token(payload)}


@transaction.atomic
def save_project_routing(actor, project_type, data):
    lock_structure_mutation()
    require_admin(actor)
    if not data["reason"].strip() or len(data["reason"]) > 1000:
        raise HttpError(422, "变更原因必须为1至1000字")
    payload = _policy_payload(project_type, data)
    _verify(data["preview_token"], payload)
    policy, _ = ProjectApprovalPolicy.objects.get_or_create(project_type=project_type)
    policy.version += 1
    policy.enabled = data["enabled"]
    policy.save()
    ProjectApprovalPolicyVersion.objects.create(
        policy=policy,
        version=policy.version,
        enabled=policy.enabled,
        sources=payload["sources"],
        preview=payload["candidates"],
        reason=data["reason"].strip(),
        actor=actor,
    )
    record_business_operation(
        actor=actor,
        action="approval.policy_published",
        object_type="project_approval_policy",
        object_id=policy.pk,
        after={"project_type": project_type, "version": policy.version, "enabled": policy.enabled},
        reason=data["reason"],
    )
    return project_routing_detail(actor, project_type)


def project_routing_detail(actor, project_type):
    from modules.iam.services import user_display_names

    require_admin(actor)
    if project_type not in TYPES:
        raise HttpError(404, "配置类型不存在")
    policy = ProjectApprovalPolicy.objects.filter(project_type=project_type).first()
    versions = list(policy.versions.order_by("-version")) if policy else []
    actor_names = user_display_names(row.actor_id for row in versions)
    latest = versions[0] if versions else None
    departments = latest.sources["departments"] if latest else []
    # Current display labels for saved selections, including empty/inactive departments.
    # Frozen candidate source labels remain unchanged in the published preview.
    department_labels = [
        {"id": row.pk, "name": row.organization_name}
        for row in Organization.objects.filter(pk__in=[row["id"] for row in departments]).order_by(
            "pk"
        )
    ]
    return {
        "project_type": project_type,
        "configured": bool(latest),
        "enabled": policy.enabled if policy else False,
        "version": policy.version if policy else 0,
        "person_ids": latest.sources["person_ids"] if latest else [],
        "departments": departments,
        "department_labels": department_labels,
        "candidates": latest.preview if latest else [],
        "history": [
            {
                "version": row.version,
                "enabled": row.enabled,
                "reason": row.reason,
                "actor_id": row.actor_id,
                "actor_name": actor_names.get(row.actor_id, "姓名未维护"),
                "created_at": row.created_at,
            }
            for row in versions
        ],
    }


def project_routing_list(actor):
    return {"items": [project_routing_detail(actor, kind) for kind in TYPES]}


def routing_for_submission(application):
    policy = ProjectApprovalPolicy.objects.filter(project_type=application.project_type).first()
    if not policy:
        return None, []
    if not policy.enabled:
        raise HttpError(409, "此类型审批配置已停用，不能提交")
    version = policy.versions.get(version=policy.version)
    rows = resolve_candidates(
        version.sources, initiator_id=application.actor_id, owner_id=application.responsible_pm_id
    )
    _assert_finishable(rows)
    return version, [row for row in rows if row["eligible"]]


def freeze_project_routing(task, application):
    version, candidates = routing_for_submission(application)
    if version:
        task.routing_version = version
        task.assignment_version = 1
        task.save(update_fields=["routing_version", "assignment_version"])
        ProjectTaskAssignment.objects.create(
            task=task,
            version=1,
            candidates=candidates,
            sources=version.sources,
            actor_id=task.initiator_id,
            reason="提交时冻结候选名单",
        )
    return task


def project_task_candidate(actor, task, *, subject=None, candidates=None):
    if not task or not task.routing_version_id or task.initiator_id == actor.pk:
        return False
    if subject is not None:
        if subject["user_id"] != actor.pk:
            return False
        if candidates is None:
            assignment = task.assignments.filter(version=task.assignment_version).first()
            candidates = assignment.candidates if assignment else []
        return routing_subject_matches(subject, task, candidates)
    return frozen_task_candidate(actor, task)


def frozen_task_candidate(actor, task):
    """Shared closed-pool identity and current source membership gate."""
    if task.initiator_id == actor.pk:
        return False
    assignment = task.assignments.filter(version=task.assignment_version).first()
    row = (
        next((row for row in assignment.candidates if row["user_id"] == actor.pk), None)
        if assignment
        else None
    )
    if not row:
        return False
    link = (
        UserPersonLink.objects.select_related("person")
        .filter(user_id=actor.pk, person_id=row["person_id"])
        .first()
    )
    if not link or not routing_identity_ready(link.person):
        return False
    return any(
        source["kind"] == "person" or row["person_id"] in _members(source)
        for source in row["sources"]
    )


def task_assignment_metadata(actor, task, *, authorization=None):
    if task and task.quotation_policy_version_id:
        from .quotation_routing import quotation_task_assignment_metadata

        return quotation_task_assignment_metadata(actor, task, authorization=authorization)
    if not task or not task.routing_version_id:
        return {
            "routing_mode": "LEGACY",
            "assignment_version": 0,
            "candidates": [],
            "can_reassign": False,
        }
    candidates = (
        authorization.get("routing_assignments", {}).get(task.pk) if authorization else None
    )
    if candidates is None:
        candidates = task.assignments.get(version=task.assignment_version).candidates
    if authorization is not None:
        can_reassign = (
            task.status == "PENDING"
            and authorization["scopes"].get("approval.reassign_project_approval") == "all"
        )
    else:
        try:
            require_admin(actor, "reassign_project_approval")
            can_reassign = task.status == "PENDING"
        except PermissionDenied:
            can_reassign = False
    return {
        "routing_mode": "CONFIGURED",
        "assignment_version": task.assignment_version,
        "candidates": candidates,
        "can_reassign": can_reassign,
    }


def _reassignment(actor, task_id, data):
    require_admin(actor, "reassign_project_approval")
    task = get_object_or_404(ApprovalTask.objects.select_related("instance"), pk=task_id)
    if (
        not task.routing_version_id
        or task.status != "PENDING"
        or task.assignment_version != data["version"]
    ):
        raise HttpError(409, "任务已处理或转派版本已更新")
    from modules.annotation.models import ProjectInitiationRequest

    application = ProjectInitiationRequest.objects.get(pk=task.instance.object_id)
    sources = _sources(data)
    rows = resolve_candidates(
        sources, initiator_id=task.initiator_id, owner_id=application.responsible_pm_id
    )
    _assert_finishable(rows)
    return task, {
        "task_id": task_id,
        "version": data["version"],
        "sources": sources,
        "candidates": rows,
    }


def preview_project_reassignment(actor, task_id, data):
    if ApprovalTask.objects.filter(pk=task_id, quotation_policy_version__isnull=False).exists():
        from .quotation_routing import preview_quotation_reassignment

        return preview_quotation_reassignment(actor, task_id, data)
    _, payload = _reassignment(actor, task_id, data)
    return {"candidates": payload["candidates"], "preview_token": _token(payload)}


@transaction.atomic
def save_project_reassignment(actor, task_id, data):
    if ApprovalTask.objects.filter(pk=task_id, quotation_policy_version__isnull=False).exists():
        from .quotation_routing import save_quotation_reassignment

        return save_quotation_reassignment(actor, task_id, data)
    lock_structure_mutation()
    task, payload = _reassignment(actor, task_id, data)
    _verify(data["preview_token"], payload)
    if not data["reason"].strip() or len(data["reason"]) > 1000:
        raise HttpError(422, "转派原因必须为1至1000字")
    before = task.assignments.get(version=task.assignment_version).candidates
    task.assignment_version += 1
    task.save(update_fields=["assignment_version"])
    ProjectTaskAssignment.objects.create(
        task=task,
        version=task.assignment_version,
        actor=actor,
        reason=data["reason"].strip(),
        sources=payload["sources"],
        candidates=[row for row in payload["candidates"] if row["eligible"]],
    )
    from .progress import freeze

    freeze(task)
    record_business_operation(
        actor=actor,
        action="approval.task_reassigned",
        object_type="approval_task",
        object_id=task.pk,
        before={"candidates": before},
        after={"candidates": payload["candidates"], "version": task.assignment_version},
        reason=data["reason"],
    )
    return task_assignment_metadata(actor, task)


def project_routing_options(actor, *, kind="person", search="", offset=0, limit=50):
    try:
        require_admin(actor)
    except PermissionDenied:
        require_admin(actor, "reassign_project_approval")
    if kind == "department":
        query = Organization.objects.filter(
            status="ACTIVE", organization_name__icontains=search
        ).order_by("pk")
        return {
            "count": query.count(),
            "items": [
                {"id": row.pk, "name": row.organization_name}
                for row in query[offset : offset + limit]
            ],
        }
    from modules.hr.services import current_employee_q

    # 审批离职只写 employment_status=LEFT；候选人必须按在职口径过滤，不能只看 status。
    query = (
        Person.objects.filter(current_employee_q())
        .filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
        .order_by("pk")
    )
    return {
        "count": query.count(),
        "items": [{"id": row.pk, "name": row.name} for row in query[offset : offset + limit]],
    }


def reassignable_project_tasks(actor, *, offset=0, limit=50, search="", task_type=""):
    from django.db.models import F

    from modules.iam.services import active_person_id, project_authorization_summary

    from .quotation_routing import (
        quotation_task_access_projection,
        quotation_task_queue_projection,
    )

    granular = business_permissions_enabled()
    authorization = project_authorization_summary(actor, granular=granular)
    if authorization["scopes"].get("approval.reassign_project_approval", "none") == "none":
        raise PermissionDenied
    authorization.update(granular=granular, person_id=active_person_id(actor))
    query = ApprovalTask.objects.filter(
        Q(routing_version__isnull=False) | Q(quotation_policy_version__isnull=False),
        status="PENDING",
    )
    if task_type:
        query = query.filter(instance__object_type=task_type)
    if search.strip():
        query = query.filter(
            Q(details__snapshot__project_name__icontains=search.strip())
            | Q(details__snapshot__initiator_name__icontains=search.strip())
            | Q(initiator__logingrant__display_name__icontains=search.strip())
        )
    tasks = list(
        query.select_related(
            "instance", "quotation_policy_version__policy", "initiator__logingrant"
        ).order_by("-pk")
    )
    quotation_task_access_projection(
        actor,
        [task for task in tasks if task.quotation_policy_version_id],
        authorization=authorization,
    )
    visible = []
    for task in tasks:
        projection = {}
        if task.quotation_policy_version_id:
            projection = quotation_task_queue_projection(actor, task, authorization=authorization)
            if projection is None:
                continue
        visible.append((task, projection))
    page = visible[offset : offset + limit]
    authorization.setdefault("routing_assignments", {}).update(
        {
            row.task_id: row.candidates
            for row in ProjectTaskAssignment.objects.filter(
                task_id__in=[task.pk for task, _ in page if not task.quotation_policy_version_id],
                version=F("task__assignment_version"),
            )
        }
    )
    return {
        "count": len(visible),
        "items": [
            {
                "id": task.pk,
                "title": task.details.get("snapshot", {}).get("project_name", ""),
                "application_id": task.instance.object_id,
                "object_type": task.instance.object_type,
                "object_id": task.instance.object_id,
                "initiator_id": task.initiator_id,
                "initiator_name": task.details.get("snapshot", {}).get("initiator_name")
                or getattr(getattr(task.initiator, "logingrant", None), "display_name", ""),
                "created_at": task.created_at,
                **projection,
                **task_assignment_metadata(actor, task, authorization=authorization),
            }
            for task, projection in page
        ],
    }


def project_task_review_allowed(actor, task, operation):
    if not project_task_candidate(actor, task):
        return False
    from modules.annotation.models import ProjectInitiationRequest

    app = ProjectInitiationRequest.objects.get(pk=task.instance.object_id)
    permissions = _permissions(actor, app.responsible_pm_id)
    return permissions["view_application"] and permissions.get(operation, False)


def configured_project_routing_types():
    return set(ProjectApprovalPolicy.objects.values_list("project_type", flat=True))


def assigned_project_application_ids(actor):
    from django.db.models import F

    tasks = ApprovalTask.objects.filter(
        status="PENDING",
        routing_version__isnull=False,
        round=F("instance__current_round"),
        assignments__version=F("assignment_version"),
        assignments__candidates__contains=[{"user_id": actor.pk}],
    ).select_related("instance")
    result = [task.instance.object_id for task in tasks if project_task_candidate(actor, task)]
    from modules.iam.services import active_person_id, project_authorization_summary

    from .quotation_routing import quotation_task_access_projection

    quote_tasks = list(
        ApprovalTask.objects.filter(
            status="PENDING",
            instance__approval_type="PROJECT_INITIATION",
            quotation_policy_version__isnull=False,
        ).select_related("instance", "quotation_policy_version__policy")
    )
    if quote_tasks:
        granular = business_permissions_enabled()
        auth = project_authorization_summary(actor, granular=granular)
        auth.update(granular=granular, person_id=active_person_id(actor))
        access = quotation_task_access_projection(actor, quote_tasks, authorization=auth)
        result.extend(task.instance.object_id for task in quote_tasks if access[task.pk]["read"])
    return result


def project_task_handler(actor, task):
    """A handled snapshot belongs to the frozen human, not a later account binding."""
    if not task.routing_version_id or task.status == "PENDING" or task.handled_by_id != actor.pk:
        return False
    assignment = task.assignments.filter(version=task.assignment_version).first()
    row = (
        next((row for row in assignment.candidates if row["user_id"] == actor.pk), None)
        if assignment
        else None
    )
    if not row:
        return False
    link = (
        UserPersonLink.objects.select_related("person")
        .filter(user_id=actor.pk, person_id=row["person_id"])
        .first()
    )
    return bool(link and routing_identity_ready(link.person))


def routing_subject_matches(subject, task, candidates, *, handled=False):
    if not subject["ready"]:
        return False
    row = next(
        (
            row
            for row in candidates
            if row["user_id"] == subject["user_id"] and row["person_id"] == subject["person_id"]
        ),
        None,
    )
    if not row:
        return False
    if handled:
        return task.handled_by_id == subject["user_id"] and task.status != "PENDING"
    if task.initiator_id == subject["user_id"]:
        return False
    return any(
        source["kind"] == "person"
        or source["id"]
        in (
            subject["ancestor_ids"]
            if source.get("include_descendants")
            else subject["department_ids"]
        )
        for source in row["sources"]
    )


def project_review_replay_allowed(actor, task_id, application_id, operation):
    from .quotation_routing import quotation_review_replay_allowed

    if ApprovalTask.objects.filter(
        Q(quotation_policy_version__isnull=False) | Q(details__snapshot__quotation_composite=True),
        pk=task_id,
    ).exists():
        return quotation_review_replay_allowed(actor, task_id, application_id, operation)
    from modules.iam.services import application_scope_allows, project_authorization_summary

    task = (
        ApprovalTask.objects.select_related("instance")
        .filter(
            pk=task_id,
            instance__approval_type="PROJECT_INITIATION",
            instance__object_id=application_id,
            routing_version__isnull=False,
        )
        .first()
    )
    if not task:
        return False
    from modules.iam.services import business_permissions_enabled

    granular = business_permissions_enabled()
    auth = project_authorization_summary(actor, granular=granular)
    assignment = task.assignments.get(version=task.assignment_version)
    if not routing_subject_matches(
        auth["routing_subject"], task, assignment.candidates, handled=True
    ):
        return False
    if not granular:
        return auth["reviewer_eligible"]
    from modules.annotation.models import ProjectInitiationRequest

    owner = task.details.get("snapshot", {}).get(
        "pm_id"
    ) or ProjectInitiationRequest.objects.values_list("responsible_pm_id", flat=True).get(
        pk=application_id
    )
    return all(
        application_scope_allows(
            auth["application_context"], "annotation." + code, owner_person_id=owner, assigned=True
        )
        for code in ("view_application", operation)
    )
