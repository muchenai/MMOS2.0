"""Quotation decisions freeze one candidate pool and recheck live authority at review."""

from copy import deepcopy

from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.models import UserPersonLink
from modules.iam.services import (
    application_has_permission,
    business_permissions_enabled,
    project_has_permission,
)
from modules.organization.services import lock_structure_mutation

from ..models import (
    ApprovalTask,
    ProjectApprovalPolicy,
    ProjectTaskAssignment,
    QuotationApprovalPolicy,
    QuotationApprovalPolicyVersion,
)
from ..routing_schemas import RoutingReassignmentSave, RoutingSources
from .quotation_policies import DEFAULT_MODE, preview_token, validate_kind, verify_preview
from .routing import (
    _assert_finishable,
    _permissions,
    _sources,
    frozen_task_candidate,
    require_admin,
    resolve_candidates,
)


def _quotation_permissions(actor, kind, owner_id, *, assigned=True):
    from modules.iam.services import project_authorization_summary

    granular = business_permissions_enabled()
    authorization = project_authorization_summary(actor, granular=granular)
    return _summary_permissions(authorization, kind, owner_id, granular=granular, assigned=assigned)


def _summary_permissions(
    authorization, kind, owner_id, *, granular, assigned=True, requires_history_adjustment=False
):
    from modules.iam.services import application_scope_allows

    def allowed(op):
        scope = authorization["scopes"].get("annotation." + op, "none")
        if owner_id is None:
            return scope != "none"
        own = authorization["routing_subject"]["person_id"] == owner_id
        return scope == "all" or scope == "self" and own or scope == "all_except_self" and not own

    review = "review_quotation_amendment" if kind == "QUOTATION_AMENDMENT" else "review_quotation"
    quote_allowed = all(allowed(op) for op in ("view_project", "view_quotation", review))
    if kind == "QUOTATION_AMENDMENT" and requires_history_adjustment:
        quote_allowed = quote_allowed and allowed("adjust_quotation_history")
    if kind == "ORDINARY_QUOTATION" and not granular:
        quote_allowed = quote_allowed and allowed("manage_all_projects")
    if kind != "SUBPROJECT_INITIAL":
        return dict(
            view_application=quote_allowed,
            approve_application=quote_allowed,
            return_application=quote_allowed,
        )
    if granular:
        app = {
            op: application_scope_allows(
                authorization["application_context"],
                "annotation." + op,
                owner_person_id=owner_id,
                assigned=assigned,
            )
            for op in ("view_application", "approve_application", "return_application")
        }
    else:
        app = dict.fromkeys(
            ("view_application", "approve_application", "return_application"),
            authorization["reviewer_eligible"] and allowed("view_project"),
        )
    return {key: quote_allowed and allowed for key, allowed in app.items()}


def quotation_candidates(
    kind,
    sources,
    *,
    initiator_id=None,
    owner_id=None,
    assigned=True,
    authorizations=None,
    requires_history_adjustment=False,
):
    from modules.iam.services import project_authorization_summary

    cache = authorizations if authorizations is not None else {}
    granular = business_permissions_enabled()

    def permissions(actor, owner):
        if actor.pk not in cache:
            cache[actor.pk] = project_authorization_summary(actor, granular=granular)
        return _summary_permissions(
            cache[actor.pk],
            kind,
            owner,
            granular=granular,
            assigned=assigned,
            requires_history_adjustment=requires_history_adjustment,
        )

    return resolve_candidates(
        sources,
        initiator_id=initiator_id,
        owner_id=owner_id,
        permissions_resolver=permissions,
        authorization_cache=cache,
        granular=granular,
    )


@transaction.atomic
def quotation_policy_decision(
    actor,
    kind,
    owner_person_id,
    *,
    has_bypass=False,
    for_submission=False,
    requires_history_adjustment=False,
):
    """Call inside the business write transaction so the structure lock spans the write."""
    validate_kind(kind)
    if type(owner_person_id) is not int or owner_person_id <= 0:
        raise HttpError(422, "报价审批决策必须提供业务负责人")
    if for_submission:
        lock_structure_mutation()
    policy = QuotationApprovalPolicy.objects.filter(kind=kind).first()
    version = policy.versions.get(version=policy.version) if policy else None
    mode = version.mode if version else DEFAULT_MODE
    bypass = (
        "apply_quotation_amendment" if kind == "QUOTATION_AMENDMENT" else "bypass_quotation_review"
    )
    direct = bool(
        mode == DEFAULT_MODE
        and has_bypass
        and project_has_permission(actor, "annotation." + bypass, owner_person_id=owner_person_id)
    )
    rows = []
    if version and not direct:
        rows = quotation_candidates(
            kind,
            version.sources,
            initiator_id=actor.pk,
            owner_id=owner_person_id,
            requires_history_adjustment=requires_history_adjustment,
        )
        if for_submission:
            _assert_finishable(rows)
    elif for_submission and not direct:
        if (
            kind == "SUBPROJECT_INITIAL"
            and ProjectApprovalPolicy.objects.filter(project_type="SUBPROJECT").exists()
        ):
            raise HttpError(409, "已有子项目立项策略，请先发布子项目立项及报价审批策略")
        # Legacy authority is checked for viability only; this creates no assignment or grant.
        from modules.iam.services import project_authorization_summary

        granular = business_permissions_enabled()
        for link in UserPersonLink.objects.select_related("user").exclude(user_id=actor.pk):
            auth = project_authorization_summary(link.user, granular=granular)
            if (
                auth["routing_subject"]["ready"]
                and _summary_permissions(
                    auth,
                    kind,
                    owner_person_id,
                    granular=granular,
                    assigned=False,
                    requires_history_adjustment=requires_history_adjustment,
                )["approve_application"]
            ):
                break
        else:
            _assert_finishable([])
    return dict(
        kind=kind,
        mode=mode,
        direct=direct,
        policy_version_id=version.pk if version else None,
        candidates=[row for row in rows if row["eligible"]],
    )


@transaction.atomic
def freeze_quotation_routing(task, decision):
    """Persist exactly the earlier decision; never look up the current policy version."""
    validate_kind(decision["kind"])
    if decision["direct"]:
        raise HttpError(409, "免审决策不能创建人工审批任务")
    _task_owner(task, kind=decision["kind"])
    from .progress import freeze

    if not decision["policy_version_id"]:
        return freeze(task)
    if task.routing_version_id or task.quotation_policy_version_id or task.assignment_version:
        raise HttpError(409, "任务已冻结审批分派")
    version = QuotationApprovalPolicyVersion.objects.select_related("policy").get(
        pk=decision["policy_version_id"]
    )
    if version.policy.kind != decision["kind"] or version.mode != decision["mode"]:
        raise HttpError(409, "报价审批决策与策略版本不符")
    _assert_finishable(decision["candidates"])
    task.quotation_policy_version = version
    task.assignment_version = 1
    task.save(update_fields=["quotation_policy_version", "assignment_version"])
    ProjectTaskAssignment.objects.create(
        task=task,
        version=1,
        candidates=deepcopy(decision["candidates"]),
        sources=deepcopy(version.sources),
        actor_id=task.initiator_id,
        reason="提交时冻结报价审批候选名单",
    )
    return freeze(task)


def _quotation_task_kind(task):
    if not task:
        return None
    if task.quotation_policy_version_id:
        return task.quotation_policy_version.policy.kind
    snapshot = task.details.get("snapshot", {})
    if snapshot.get("quotation_composite"):
        return "SUBPROJECT_INITIAL"
    policy = snapshot.get("quotation_policy")
    if policy is not None:
        return policy.get("kind", "INVALID") if isinstance(policy, dict) else "INVALID"
    return None


def quotation_task_review_allowed(actor, task, *, owner_person_id, decision="APPROVE"):
    kind = _quotation_task_kind(task)
    if kind is None:
        return True
    if type(owner_person_id) is not int or owner_person_id <= 0:
        return False
    from django.http import Http404

    try:
        if _task_owner(task, kind=kind) != owner_person_id:
            return False
    except (Http404, HttpError):
        return False
    if decision not in ("APPROVE", "APPROVED", "RETURN", "RETURNED"):
        return False
    if not task.quotation_policy_version_id:
        # A default-policy binding check is still only a gate, not permission.
        return True
    if not frozen_task_candidate(actor, task):
        return False
    kind = task.quotation_policy_version.policy.kind
    permissions = _quotation_permissions(actor, kind, owner_person_id)
    operation = (
        "approve_application" if decision in ("APPROVE", "APPROVED") else "return_application"
    )
    return permissions["view_application"] and permissions[operation]


def quotation_task_assignment_metadata(actor, task, *, authorization=None):
    from django.core.exceptions import PermissionDenied

    if not task or not task.quotation_policy_version_id:
        return dict(routing_mode="LEGACY", assignment_version=0, candidates=[], can_reassign=False)
    if authorization is not None and task.pk in authorization.get("quotation_task_access", {}):
        candidates = authorization.get("routing_assignments", {}).get(task.pk, [])
        can_reassign = (
            task.status == "PENDING"
            and authorization["quotation_task_access"][task.pk]["read"]
            and authorization["scopes"].get("approval.reassign_project_approval") == "all"
        )
    else:
        assignment = task.assignments.filter(version=task.assignment_version).first()
        candidates = assignment.candidates if assignment else []
        try:
            require_admin(actor, "reassign_project_approval")
            can_reassign = (
                task.status == "PENDING"
                and quotation_task_queue_projection(actor, task) is not None
            )
        except PermissionDenied:
            can_reassign = False
    return dict(
        routing_mode="QUOTATION_POLICY",
        assignment_version=task.assignment_version,
        candidates=candidates,
        can_reassign=can_reassign,
        quotation_policy_kind=task.quotation_policy_version.policy.kind,
        quotation_policy_mode=task.quotation_policy_version.mode,
    )


def _task_owner(task, *, kind=None, pending=True, subjects=None):
    """Only explicit read-only domain model queries; no application internals or writes."""
    from modules.annotation.models import ProjectInitiationRequest, ProjectQuote, QuotationAmendment

    instance = task.instance
    kind = kind or task.quotation_policy_version.policy.kind
    if (
        not instance
        or (
            task.round != instance.current_round if pending else task.round > instance.current_round
        )
        or (pending and (task.status != "PENDING" or instance.status != "PENDING"))
    ):
        raise HttpError(409, "审批任务轮次或状态不匹配")
    if kind == "ORDINARY_QUOTATION" and (instance.approval_type, instance.object_type) == (
        "PROJECT_QUOTATION",
        "project_quote",
    ):
        quote = (
            subjects.get((instance.object_type, instance.object_id))
            if subjects is not None
            else get_object_or_404(
                ProjectQuote.objects.values(
                    "project_id", "project__pm_id", "source", "round", "status", "submitted_by_id"
                ),
                pk=instance.object_id,
            )
        )
        if (
            not quote
            or not quote["project_id"]
            or quote["source"] != "ORDINARY"
            or quote["round"] != task.round
            or quote["submitted_by_id"] != task.initiator_id
            or pending
            and quote["status"] != "SUBMITTED"
        ):
            raise HttpError(409, "任务报价对象与策略类型不符")
        return quote["project__pm_id"]
    if kind == "SUBPROJECT_INITIAL" and (instance.approval_type, instance.object_type) == (
        "PROJECT_INITIATION",
        "project_initiation_request",
    ):
        app = (
            subjects.get((instance.object_type, instance.object_id))
            if subjects is not None
            else get_object_or_404(
                ProjectInitiationRequest.objects.values(
                    "responsible_pm_id", "status", "project_id", "actor_id", "details"
                ),
                pk=instance.object_id,
                project_type="SUBPROJECT",
            )
        )
        if (
            not app
            or app["actor_id"] != task.initiator_id
            or (
                len(app["details"].get("submissions", [])) != task.round
                if pending
                else len(app["details"].get("submissions", [])) < task.round
            )
            or pending
            and (app["status"] != "SUBMITTED" or app["project_id"])
        ):
            raise HttpError(409, "子项目申请与任务轮次或状态不匹配")
        if pending:
            return app["responsible_pm_id"]
        # A returned application may now belong to another PM; historical authority
        # follows this task's immutable submitted round, never the editable draft.
        owner = task.details.get("snapshot", {}).get("pm_id")
        if type(owner) is not int or owner <= 0:
            raise HttpError(409, "子项目任务缺少冻结负责人")
        return owner
    if kind == "QUOTATION_AMENDMENT" and (instance.approval_type, instance.object_type) == (
        "PROJECT_QUOTATION_AMENDMENT",
        "quotation_amendment",
    ):
        amendment = (
            subjects.get((instance.object_type, instance.object_id))
            if subjects is not None
            else get_object_or_404(
                QuotationAmendment.objects.values("project__pm_id", "actor_id", "status"),
                pk=instance.object_id,
            )
        )
        if (
            not amendment
            or task.round != 1
            or amendment["actor_id"] != task.initiator_id
            or pending
            and amendment["status"] != "SUBMITTED"
        ):
            raise HttpError(409, "报价修改与任务轮次或状态不匹配")
        return amendment["project__pm_id"]
    raise HttpError(409, "任务对象与报价策略类型不符")


def quotation_policy_projection(actor=None, *, granular=None, kinds=None):
    """Resolve configured candidate sources once per read, never scan legacy users."""

    result = {}
    cache = {}
    if granular is None and actor is not None:
        granular = business_permissions_enabled()
    versions = QuotationApprovalPolicyVersion.objects.select_related("policy").filter(
        version=F("policy__version")
    )
    if kinds is not None:
        versions = versions.filter(policy__kind__in=kinds)
    for row in versions:
        projection = dict(kind=row.policy.kind, mode=row.mode, policy_version_id=row.pk)
        if actor is not None:
            try:
                candidates = quotation_candidates(
                    row.policy.kind, row.sources, initiator_id=actor.pk, authorizations=cache
                )
            except HttpError:
                candidates = []
            projection["_reviewers"] = [
                cache[item["user_id"]] for item in candidates if item["eligible"]
            ]
            projection["_granular"] = granular
        result[row.policy.kind] = projection
    if (
        "SUBPROJECT_INITIAL" not in result
        and (kinds is None or "SUBPROJECT_INITIAL" in kinds)
        and ProjectApprovalPolicy.objects.filter(project_type="SUBPROJECT").exists()
    ):
        result["SUBPROJECT_INITIAL"] = dict(
            kind="SUBPROJECT_INITIAL",
            mode=DEFAULT_MODE,
            policy_version_id=None,
            blocked_reason="已有子项目立项策略，请先发布子项目立项及报价审批策略",
        )
    return result


def quotation_policy_capability(projection, kind, owner_person_id, *, has_bypass=False):
    """Pure object-scope evaluation of a caller-owned projection; no row queries."""
    policy = projection.get(kind, {})
    mode = policy.get("mode", DEFAULT_MODE)
    direct = bool(mode == DEFAULT_MODE and has_bypass)
    blocked = "" if direct else policy.get("blocked_reason", "")
    if (
        not direct
        and "_reviewers" in policy
        and not any(
            _summary_permissions(auth, kind, owner_person_id, granular=policy["_granular"])[
                "approve_application"
            ]
            for auth in policy["_reviewers"]
        )
    ):
        blocked = "没有可通过审批的有效非本人候选人"
    return dict(
        kind=kind,
        mode=mode,
        policy_version_id=policy.get("policy_version_id"),
        direct=direct,
        blocked_reason=blocked,
    )


def _quotation_task_facts(tasks):
    from modules.annotation.models import ProjectInitiationRequest, ProjectQuote, QuotationAmendment

    specs = {
        "project_quote": (
            ProjectQuote,
            ("project_id", "project__pm_id", "source", "round", "status", "submitted_by_id"),
        ),
        "project_initiation_request": (
            ProjectInitiationRequest,
            ("responsible_pm_id", "status", "project_id", "actor_id", "details", "project_type"),
        ),
        "quotation_amendment": (QuotationAmendment, ("project__pm_id", "actor_id", "status")),
    }
    subjects = {}
    for object_type, (model, fields) in specs.items():
        ids = [
            task.instance.object_id for task in tasks if task.instance.object_type == object_type
        ]
        if ids:
            subjects.update(
                {
                    (object_type, row["pk"]): row
                    for row in model.objects.filter(pk__in=ids).values("pk", *fields)
                }
            )
    assignments = {
        row.task_id: row.candidates
        for row in ProjectTaskAssignment.objects.filter(
            task_id__in=[task.pk for task in tasks], version=F("task__assignment_version")
        )
    }
    return subjects, assignments


def quotation_task_access_projection(actor, tasks, *, authorization, facts=None):
    """Bulk live authorization for frozen quote tasks within one read request."""
    from modules.iam.services import application_scope_allows

    from .routing import routing_subject_matches

    tasks = [task for task in tasks if _quotation_task_kind(task) is not None]
    subjects, assignments = facts if facts is not None else _quotation_task_facts(tasks)
    authorization.setdefault("routing_assignments", {}).update(assignments)
    result = {}
    for task in tasks:
        kind = _quotation_task_kind(task)
        try:
            owner = _task_owner(
                task, kind=kind, pending=task.status == "PENDING", subjects=subjects
            )
        except HttpError:
            result[task.pk] = dict(read=False, approve=False, returnable=False)
            continue
        own = authorization["person_id"] == owner

        def allowed(code, *, own=own):
            scope = authorization["scopes"].get("annotation." + code, "none")
            return (
                scope == "all" or scope == "self" and own or scope == "all_except_self" and not own
            )

        assigned = bool(
            task.quotation_policy_version_id
            and routing_subject_matches(
                authorization["routing_subject"], task, assignments.get(task.pk, [])
            )
        )
        read = bool(owner and allowed("view_project") and allowed("view_quotation"))
        review = (
            read
            and (assigned or not task.quotation_policy_version_id and task.initiator_id != actor.pk)
            and allowed(
                "review_quotation_amendment"
                if kind == "QUOTATION_AMENDMENT"
                else "review_quotation"
            )
        )
        if kind == "ORDINARY_QUOTATION" and not authorization["granular"]:
            review = review and allowed("manage_all_projects")
        approve = returnable = review
        if kind == "SUBPROJECT_INITIAL":
            if (
                subjects.get(("project_initiation_request", task.instance.object_id), {}).get(
                    "project_type"
                )
                != "SUBPROJECT"
            ):
                read = approve = returnable = False
            elif authorization["granular"]:

                def app_allowed(code, *, owner=owner, assigned=assigned):
                    return application_scope_allows(
                        authorization["application_context"],
                        "annotation." + code,
                        owner_person_id=owner,
                        assigned=assigned,
                    )

                read = read and app_allowed("view_application")
                approve = review and read and app_allowed("approve_application")
                returnable = review and read and app_allowed("return_application")
            else:
                approve = returnable = review and authorization["reviewer_eligible"]
        result[task.pk] = dict(
            read=read, approve=approve, returnable=returnable, owner_person_id=owner
        )
    authorization.setdefault("quotation_task_access", {}).update(result)
    return result


def quotation_review_projection(actor, approval_type, object_ids, *, authorization):
    tasks = list(
        ApprovalTask.objects.filter(
            Q(quotation_policy_version__isnull=False)
            | (
                Q(details__snapshot__quotation_policy__isnull=False)
                & ~Q(details__snapshot__quotation_policy=None)
            ),
            instance__approval_type=approval_type,
            instance__object_id__in=object_ids,
            status="PENDING",
        ).select_related("instance", "quotation_policy_version__policy")
    )
    access = quotation_task_access_projection(actor, tasks, authorization=authorization)
    return {
        task.instance.object_id: access[task.pk]["approve"] or access[task.pk]["returnable"]
        for task in tasks
    }


def quotation_review_replay_allowed(actor, task_id, application_id, operation):
    from modules.iam.services import active_person_id, project_authorization_summary

    task = (
        ApprovalTask.objects.select_related("instance", "quotation_policy_version__policy")
        .filter(
            Q(quotation_policy_version__isnull=False)
            | Q(details__snapshot__quotation_composite=True),
            pk=task_id,
            instance__approval_type="PROJECT_INITIATION",
            instance__object_type="project_initiation_request",
            instance__object_id=application_id,
            handled_by=actor,
        )
        .exclude(status="PENDING")
        .first()
    )
    if not task:
        return False
    granular = business_permissions_enabled()
    auth = project_authorization_summary(actor, granular=granular)
    auth.update(granular=granular, person_id=active_person_id(actor))
    access = quotation_task_access_projection(actor, [task], authorization=auth)[task.pk]
    return (
        access["read"] and access["approve" if operation == "approve_application" else "returnable"]
    )


def quotation_task_read_allowed(actor, task, owner_person_id):
    if owner_person_id is None or not all(
        project_has_permission(actor, "annotation." + op, owner_person_id=owner_person_id)
        for op in ("view_project", "view_quotation")
    ):
        return False
    if task.quotation_policy_version.policy.kind != "SUBPROJECT_INITIAL":
        return True
    if business_permissions_enabled():
        return application_has_permission(
            actor,
            "annotation.view_application",
            owner_person_id=owner_person_id,
            assigned=frozen_task_candidate(actor, task),
        )
    return _permissions(actor, owner_person_id)["view_application"]


def quotation_task_queue_projection(actor, task, *, authorization=None):
    from django.http import Http404

    if authorization is not None:
        access = authorization["quotation_task_access"].get(task.pk, {})
        if not access.get("read"):
            return None
        # Legacy queue reads additionally require the existing PMO reviewer
        # qualification; broader todo read projections must not remove this gate.
        if (
            task.quotation_policy_version.policy.kind == "SUBPROJECT_INITIAL"
            and not authorization["granular"]
            and not authorization["reviewer_eligible"]
        ):
            return None
        return {"owner_person_id": access["owner_person_id"]}
    if not task.instance or task.round != task.instance.current_round:
        return None
    try:
        owner = _task_owner(task)
    except (Http404, HttpError):
        return None
    if not quotation_task_read_allowed(actor, task, owner):
        return None
    return {"owner_person_id": owner}


def _reassignment(actor, task_id, data):
    require_admin(actor, "reassign_project_approval")
    task = get_object_or_404(
        ApprovalTask.objects.select_related("instance", "quotation_policy_version__policy"),
        pk=task_id,
    )
    if (
        not task.quotation_policy_version_id
        or not task.instance_id
        or task.round != task.instance.current_round
        or task.status != "PENDING"
        or task.assignment_version != data["version"]
    ):
        raise HttpError(409, "任务已处理或转派版本已更新")
    owner = _task_owner(task)
    if owner is None:
        raise HttpError(409, "任务缺少有效业务负责人")
    from django.core.exceptions import PermissionDenied

    if not quotation_task_read_allowed(actor, task, owner):
        raise PermissionDenied
    sources = _sources(data)
    requires_history_adjustment = False
    if task.quotation_policy_version.policy.kind == "QUOTATION_AMENDMENT":
        from modules.annotation.models import QuotationAmendment

        requires_history_adjustment = bool(
            QuotationAmendment.objects.values_list("history", flat=True).get(
                pk=task.instance.object_id
            )
        )
    rows = quotation_candidates(
        task.quotation_policy_version.policy.kind,
        sources,
        initiator_id=task.initiator_id,
        owner_id=owner,
        requires_history_adjustment=requires_history_adjustment,
    )
    _assert_finishable(rows)
    if not data["reason"].strip():
        raise HttpError(422, "转派原因必须为1至1000字")
    return task, dict(
        task_id=task_id,
        version=data["version"],
        sources=sources,
        candidates=rows,
        kind=task.quotation_policy_version.policy.kind,
        owner_person_id=owner,
        reason=data["reason"].strip(),
    )


def preview_quotation_reassignment(actor, task_id, data):
    data = RoutingSources.model_validate(data).model_dump()
    _, payload = _reassignment(actor, task_id, data)
    return {"candidates": payload["candidates"], "preview_token": preview_token(payload)}


@transaction.atomic
def save_quotation_reassignment(actor, task_id, data):
    lock_structure_mutation()
    data = RoutingReassignmentSave.model_validate(data).model_dump()
    task, payload = _reassignment(actor, task_id, data)
    # Serialize against the domain's review transaction as well as authorization changes.
    task = ApprovalTask.objects.select_for_update().get(pk=task.pk)
    if (
        task.status != "PENDING"
        or task.assignment_version != data["version"]
        or not task.instance_id
        or task.round != task.instance.current_round
    ):
        raise HttpError(409, "任务已处理或转派版本已更新")
    verify_preview(data["preview_token"], payload)
    before = task.assignments.get(version=task.assignment_version).candidates
    task.assignment_version += 1
    task.save(update_fields=["assignment_version"])
    ProjectTaskAssignment.objects.create(
        task=task,
        version=task.assignment_version,
        actor=actor,
        reason=payload["reason"],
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
        reason=payload["reason"],
    )
    return quotation_task_assignment_metadata(actor, task)
