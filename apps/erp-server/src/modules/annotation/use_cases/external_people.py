"""Project-scoped external registry and explicit, audited identity maintenance."""

import hashlib
import json
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, F, Max, Min, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.models import User
from modules.iam.services import (
    authorization_read_scope,
    business_permission_scope,
    business_permissions_enabled,
    project_permission_scope,
)
from modules.integration.services import ProjectTableSourceError
from modules.organization.services import lock_structure_mutation

from ..models import (
    ExternalSourceIdentity,
    ExternalWorkSubject,
    Project,
    ProjectMember,
    ProjectOutputFact,
    ProjectOutputParticipation,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import project_for_actor, scoped_rows, visible_projects
from .external_output_identity import (
    create_external_subject,
    merge_external_output_participation,
    refresh_external_participation,
)
from .output_access import output_sync_allowed
from .output_participation import merge_participation_candidates
from .project_read_authorization import ProjectReadAuthorization

MANAGE = "annotation.manage_external_people"
PREVIEW_SALT = "annotation.external-people-reconcile.v1"


def _actor(actor):
    fresh = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    ).first()
    if fresh is None:
        raise PermissionDenied
    return fresh


def _manage(actor, operation):
    scope = (
        business_permission_scope if business_permissions_enabled() else project_permission_scope
    )
    return (
        scope(actor, "annotation." + operation if business_permissions_enabled() else MANAGE)
        == "all"
    )


def _view_projects(actor):
    rows = visible_projects(actor)
    if not business_permissions_enabled():
        return rows
    code = "annotation.view_external_people"
    if business_permission_scope(actor, code) == "none":
        raise PermissionDenied
    return scoped_rows(actor, rows, code, "pm_id")


def _page(offset, limit):
    if offset < 0 or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数无效，limit须为1至100")


def _subject_projects(subject_ids):
    projects = set()
    for model in (
        ExternalSourceIdentity,
        ProjectOutputFact,
        ProjectOutputParticipation,
        ProjectMember,
    ):
        projects.update(
            model.objects.filter(external_subject_id__in=subject_ids).values_list(
                "project_id", flat=True
            )
        )
    return projects


def _visible_subjects(projects):
    return ExternalWorkSubject.objects.filter(
        Q(
            pk__in=ExternalSourceIdentity.objects.filter(project__in=projects).values(
                "external_subject_id"
            )
        )
        | Q(
            pk__in=ProjectOutputFact.objects.filter(project__in=projects).values(
                "external_subject_id"
            )
        )
        | Q(
            pk__in=ProjectOutputParticipation.objects.filter(project__in=projects).values(
                "external_subject_id"
            )
        )
        | Q(pk__in=ProjectMember.objects.filter(project__in=projects).values("external_subject_id"))
    ).exclude(identity_status="MERGED")


def _summary_permissions(actor):
    return {
        key: _manage(actor, operation)
        for key, operation in (
            ("can_verify", "verify_external_person"),
            ("can_merge", "merge_external_people"),
            ("can_split", "split_external_person"),
        )
    }


def _summary(actor, subject, visible):
    return _summaries([subject], visible, permissions=_summary_permissions(actor))[0]


def _summaries(subjects, visible, *, permissions):
    """Batch a page's relationships; hidden projects still prevent whole-subject writes."""
    if not subjects:
        return []
    project_ids = {subject.pk: set() for subject in subjects}
    formal_members = set()
    for model in (
        ExternalSourceIdentity,
        ProjectOutputFact,
        ProjectOutputParticipation,
        ProjectMember,
    ):
        for subject_id, project_id in (
            model.objects.filter(external_subject_id__in=project_ids)
            .values_list("external_subject_id", "project_id")
            .distinct()
        ):
            project_ids[subject_id].add(project_id)
            if model is ProjectMember:
                formal_members.add(subject_id)
    visible_rows = {
        p.pk: dict(project_id=p.pk, project_code=p.project_code, project_name=p.project_name)
        for p in visible.filter(pk__in=set().union(*project_ids.values())).only(
            "project_id", "project_code", "project_name"
        )
    }
    dates = {
        row["external_subject_id"]: row
        for row in ProjectOutputParticipation.objects.filter(
            external_subject_id__in=project_ids, project__in=visible
        )
        .values("external_subject_id")
        .annotate(first=Min("first_work_date"), last=Max("last_work_date"))
    }
    conflicts = set(
        _current_external_members()
        .values("external_subject_id")
        .annotate(project_count=Count("project_id", distinct=True))
        .filter(project_count__gt=1)
        .values_list("external_subject_id", flat=True)
    )
    conflicts.update(
        ProjectOutputParticipation.objects.filter(
            external_subject_id__in=project_ids, relation_review_state="PENDING_REVIEW"
        ).values_list("external_subject_id", flat=True)
    )
    return [
        dict(
            id=subject.pk,
            subject_code=subject.subject_code,
            display_name=subject.display_name,
            identity_status=subject.identity_status,
            version=subject.version,
            relation_review_state="PENDING_REVIEW" if subject.pk in conflicts else "NORMAL",
            can_resolve_project_conflict=(
                subject.pk in conflicts
                and permissions["can_verify"]
                and project_ids[subject.pk] <= visible_rows.keys()
            ),
            projects=[
                visible_rows[pk] for pk in sorted(project_ids[subject.pk]) if pk in visible_rows
            ],
            first_work_date=dates.get(subject.pk, {}).get("first"),
            last_work_date=dates.get(subject.pk, {}).get("last"),
            **{
                key: allowed
                and project_ids[subject.pk] <= visible_rows.keys()
                and subject.pk not in formal_members
                for key, allowed in permissions.items()
            },
            can_manage=any(permissions.values())
            and project_ids[subject.pk] <= visible_rows.keys()
            and subject.pk not in formal_members,
        )
        for subject in subjects
    ]


def current_part_time_subject_q(prefix="external_subject__"):
    """Match part-time externals and legacy verified unknown records; exclude suppliers."""
    return Q(**{f"{prefix}subject_type": ExternalWorkSubject.SubjectType.PART_TIME_PERSON}) | Q(
        **{
            f"{prefix}subject_type": ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
            f"{prefix}identity_status": ExternalWorkSubject.IdentityStatus.VERIFIED,
        }
    )


def _current_external_members():
    now = timezone.now()
    members = (
        ProjectMember.objects.filter(
            current_part_time_subject_q(),
            member_type=ProjectMember.MemberType.EXTERNAL,
            external_subject__is_active=True,
            status="ACTIVE",
            joined_at__lte=now,
            project__isnull=False,
        )
        .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=now))
        .exclude(
            Q(project__status__in=TERMINAL_PROJECT_STATUSES)
            | Q(external_subject__identity_status=ExternalWorkSubject.IdentityStatus.MERGED)
        )
    )
    return members


@transaction.atomic
def resolve_external_project_conflict(actor, subject_id, data):
    """Resolve only after every related project is visible to the authorized verifier."""
    lock_structure_mutation()
    actor = _actor(actor)
    if not _manage(actor, "verify_external_person"):
        raise PermissionDenied
    project_ids = _subject_projects([subject_id])
    visible = _view_projects(actor)
    if not project_ids or project_ids != set(
        visible.filter(pk__in=project_ids).values_list("pk", flat=True)
    ):
        raise PermissionDenied
    list(Project.objects.filter(pk__in=project_ids).order_by("pk").select_for_update())
    subject = get_object_or_404(ExternalWorkSubject.objects.select_for_update(), pk=subject_id)
    if _subject_projects([subject_id]) != project_ids:
        raise HttpError(409, "人员项目来源已更新，请刷新后核对")
    reason = _validate(data, subject)
    project_id = data.get("project_id")
    if project_id not in project_ids:
        raise HttpError(422, "请选择来源中已有的项目")
    project = Project.objects.get(pk=project_id)
    if (
        project.status in TERMINAL_PROJECT_STATUSES
        or subject.identity_status != "VERIFIED"
        or not subject.is_active
    ):
        raise HttpError(409, "当前项目或人员状态不允许确认在项关系")
    now = timezone.now()
    members = list(
        _current_external_members()
        .filter(external_subject=subject)
        .order_by("pk")
        .select_for_update()
    )
    before = [{"id": member.pk, "project_id": member.project_id} for member in members]
    pending = ProjectOutputParticipation.objects.filter(
        external_subject=subject, relation_review_state="PENDING_REVIEW"
    )
    current_projects = {member.project_id for member in members}
    if len(current_projects) < 2 and not pending.exists():
        raise HttpError(409, "当前没有待核对的并行项目关系")
    chosen = next((member for member in members if member.project_id == project_id), None)
    if chosen is None:
        if not pending.filter(project_id=project_id).exists():
            raise HttpError(409, "所选项目不在本次冲突核对范围")
        from .external_output_identity import external_candidate_facts

        bj = ZoneInfo("Asia/Shanghai")
        today = timezone.localdate(timezone=bj)
        facts = external_candidate_facts(project).filter(
            external_subject=subject,
            work_date__gte=today - timedelta(days=15),
            work_date__lte=today,
        )
        last_exit = (
            ProjectMember.objects.filter(project=project, external_subject=subject)
            .exclude(exited_at__isnull=True)
            .order_by("-exited_at", "-pk")
            .values_list("exited_at", "status")
            .first()
        )
        if last_exit:
            exited_at, exit_status = last_exit
            exit_date = timezone.localdate(exited_at, timezone=bj)
            if exit_status == "INACTIVE":
                facts = facts.filter(work_date__gte=exit_date)
            else:
                facts = facts.filter(work_date__gt=exit_date)
        if not facts.exists():
            raise HttpError(409, "所选项目缺少近期有效产出依据，请先核对来源及已结束关系")
    for member in members:
        if member is chosen:
            continue
        member.status, member.exited_at = "EXITED", now
        member.save(update_fields=["status", "exited_at"])
    ProjectOutputParticipation.objects.filter(external_subject=subject).update(
        relation_review_state="HISTORICAL"
    )
    ProjectOutputParticipation.objects.filter(
        external_subject=subject, project_id=project_id
    ).update(relation_review_state="NORMAL")
    if chosen is None:
        chosen = ProjectMember.objects.create(
            project=project,
            external_subject=subject,
            member_type="EXTERNAL",
            project_role="MEMBER",
            work_type="产出",
            joined_at=now,
            status="ACTIVE",
            name_snapshot=subject.display_name,
        )
    subject.version += 1
    subject.save(update_fields=["version", "updated_at"])
    _audit(
        actor,
        "project_conflict_resolved",
        subject,
        before={"members": before},
        after={"project_id": project_id, "member_id": chosen.pk, "version": subject.version},
        reason=reason,
    )
    return external_person_detail(actor, subject_id)


def external_people(actor, *, search="", project_id=None, offset=0, limit=20, current_only=False):
    actor = _actor(actor)
    _page(offset, limit)
    all_visible = _view_projects(actor)
    visible = all_visible
    if project_id is not None:
        project_for_actor(actor, project_id)
        visible = visible.filter(pk=project_id)
    if current_only:
        current = _current_external_members().filter(project__in=visible)
        subjects = ExternalWorkSubject.objects.filter(pk__in=current.values("external_subject_id"))
    else:
        subjects = _visible_subjects(visible)
    if search.strip():
        subjects = subjects.filter(
            Q(subject_code__icontains=search.strip()) | Q(display_name__icontains=search.strip())
        )
    page = list(subjects.order_by("subject_code", "pk")[offset : offset + limit])
    items = _summaries(page, all_visible, permissions=_summary_permissions(actor))
    if current_only:
        current_pairs = set(
            current.filter(external_subject_id__in=[subject.pk for subject in page]).values_list(
                "external_subject_id", "project_id"
            )
        )
        for item in items:
            item["projects"] = [
                project
                for project in item["projects"]
                if (item["id"], project["project_id"]) in current_pairs
            ]
    return dict(count=subjects.count(), items=items)


def _detail_subject(actor, subject_id):
    visible = _view_projects(actor)
    subject = get_object_or_404(_visible_subjects(visible), pk=subject_id)
    return subject, visible


def _fact_rows(subject, visible):
    return (
        ProjectOutputFact.objects.filter(external_subject=subject, project__in=visible)
        .order_by("-work_date", "-pk")
        .annotate(project_code=F("project__project_code"), project_name=F("project__project_name"))
        .values(
            "id",
            "project_id",
            "project_code",
            "project_name",
            "work_date",
            "work_type",
            "source_record_key",
        )
    )


def external_person_facts(actor, subject_id, *, offset=0, limit=50):
    actor = _actor(actor)
    _page(offset, limit)
    subject, visible = _detail_subject(actor, subject_id)
    rows = _fact_rows(subject, visible)
    return {"count": rows.count(), "items": list(rows[offset : offset + limit])}


def external_person_detail(actor, subject_id):
    actor = _actor(actor)
    subject, visible = _detail_subject(actor, subject_id)
    result = _summary(actor, subject, visible)
    rows = _fact_rows(subject, visible)
    result.update(
        sources=[
            dict(
                id=s.pk,
                project_id=s.project_id,
                project_code=s.project.project_code,
                project_name=s.project.project_name,
                logical_source_id=s.logical_source_id,
                source_name=s.source_name,
                version=s.version,
            )
            for s in ExternalSourceIdentity.objects.filter(
                external_subject=subject, project__in=visible
            )
            .select_related("project")
            .order_by("pk")
        ],
        facts=list(rows[:50]),
        fact_count=rows.count(),
    )
    return result


def _locked_subjects(actor, subject_ids, operation):
    """Sync takes project then subject locks. Never acquire a new project after subjects."""
    lock_structure_mutation()
    project_ids = _subject_projects(subject_ids)
    list(Project.objects.filter(pk__in=project_ids).order_by("pk").select_for_update())
    subjects = list(
        ExternalWorkSubject.objects.filter(pk__in=subject_ids).order_by("pk").select_for_update()
    )
    if len(subjects) != len(set(subject_ids)):
        raise HttpError(404, "外部人员不存在")
    if _subject_projects(subject_ids) != project_ids:
        raise HttpError(409, "人员关联已更新，请刷新后重试")
    actor = _actor(actor)
    if not _manage(actor, operation):
        raise PermissionDenied
    if operation in {"merge_external_people", "split_external_person"}:
        from ..models import PartTimeIdentity, PartTimeSettlementLine

        # Finance-owned identity confirmation and immutable payment evidence cannot
        # be reassigned through project-output management permissions.
        if (
            PartTimeIdentity.objects.filter(subject_id__in=subject_ids).exists()
            or PartTimeSettlementLine.objects.filter(subject_id__in=subject_ids).exists()
        ):
            raise HttpError(409, "人员已关联付款证件，暂不可合并或拆分")
    visible = set(_view_projects(actor).filter(pk__in=project_ids).values_list("pk", flat=True))
    if not project_ids or project_ids != visible:
        raise PermissionDenied
    if any(not _subject_projects([pk]) for pk in subject_ids):
        raise PermissionDenied
    if ProjectMember.objects.filter(external_subject_id__in=subject_ids).exists():
        raise HttpError(409, "该档案已有正式项目成员记录，需通过人员任职流程处理")
    if any(s.identity_status == "MERGED" or not s.is_active for s in subjects):
        raise HttpError(409, "已合并或停用的人员不可操作")
    return actor, {s.pk: s for s in subjects}, project_ids


def _validate(data, subject):
    raw_reason = data.get("reason", "")
    if not isinstance(raw_reason, str):
        raise HttpError(422, "请填写有效操作原因")
    reason = raw_reason.strip()
    if not reason or len(reason) > 1000:
        raise HttpError(422, "请填写有效操作原因")
    if data.get("version") != subject.version:
        raise HttpError(409, "记录已更新，请刷新后重试")
    return reason


def _audit(actor, action, subject, *, before, after, reason):
    record_business_operation(
        actor=actor,
        action="external_people." + action,
        object_type="external_people",
        object_id=subject.pk,
        before=before,
        after=after,
        reason=reason,
    )


@transaction.atomic
def verify_external_person(actor, subject_id, data):
    actor, subjects, _ = _locked_subjects(actor, [subject_id], "verify_external_person")
    subject = subjects[subject_id]
    reason = _validate(data, subject)
    before = dict(
        version=subject.version,
        identity_status=subject.identity_status,
        subject_type=subject.subject_type,
    )
    subject.identity_status = ExternalWorkSubject.IdentityStatus.VERIFIED
    if subject.subject_type == ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON:
        subject.subject_type = ExternalWorkSubject.SubjectType.PART_TIME_PERSON
    subject.version += 1
    subject.save(update_fields=["identity_status", "subject_type", "version", "updated_at"])
    _audit(
        actor,
        "verified",
        subject,
        before=before,
        after=dict(
            version=subject.version,
            identity_status=subject.identity_status,
            subject_type=subject.subject_type,
        ),
        reason=reason,
    )
    # A verified external identity can now be projected into the current project
    # roster from its accepted output history. Unverified identities remain history
    # only and never become current members.
    from .external_output_identity import refresh_external_participation

    for project_id in sorted(_subject_projects([subject.pk])):
        project = Project.objects.get(pk=project_id)
        refresh_external_participation(project)
    return external_person_detail(actor, subject.pk)


def _transfer_history(source, target, projects):
    for project in Project.objects.filter(pk__in=projects).order_by("pk"):
        candidates = {}
        for row in ProjectOutputParticipation.objects.filter(
            project=project, external_subject=source
        ).select_related("first_job", "last_job"):
            candidates[(target.pk, row.logical_source_id)] = dict(
                first=row.first_work_date,
                last=row.last_work_date,
                types=set(row.work_types),
                first_job=(row.first_job.requested_at, row.first_job_id),
                last_job=(row.last_job.requested_at, row.last_job_id),
            )
        merge_participation_candidates(
            project, candidates, identity_field="external_subject", apply=True
        )
        refresh_external_participation(project)


@transaction.atomic
def link_external_person(actor, subject_id, data):
    target_id = data.get("target_subject_id")
    if not isinstance(target_id, int) or target_id < 1 or subject_id == target_id:
        raise HttpError(422, "请选择不同的目标人员")
    actor, subjects, project_ids = _locked_subjects(
        actor, [subject_id, target_id], "merge_external_people"
    )
    source, target = subjects[subject_id], subjects[target_id]
    reason = _validate(data, source)
    if data.get("target_version") != target.version:
        raise HttpError(409, "目标记录已更新，请刷新后重试")
    ProjectOutputFact.objects.filter(external_subject=source).update(external_subject=target)
    ExternalSourceIdentity.objects.filter(external_subject=source).update(
        external_subject=target, version=F("version") + 1
    )
    _transfer_history(source, target, project_ids)
    old_version = source.version
    source.identity_status, source.merged_into = "MERGED", target
    source.version += 1
    source.save(update_fields=["identity_status", "merged_into", "version", "updated_at"])
    target.version += 1
    target.save(update_fields=["version", "updated_at"])
    _audit(
        actor,
        "linked",
        source,
        before={"version": old_version},
        after={
            "version": source.version,
            "identity_status": "MERGED",
            "target_subject_id": target.pk,
            "target_version": target.version,
            "project_ids": sorted(project_ids),
        },
        reason=reason,
    )
    return external_person_detail(actor, target.pk)


@transaction.atomic
def split_external_person(actor, subject_id, data):
    actor, subjects, _ = _locked_subjects(actor, [subject_id], "split_external_person")
    source = subjects[subject_id]
    reason = _validate(data, source)
    raw_name = data.get("display_name", "")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    ids = data.get("fact_ids", [])
    if (
        not name
        or len(name) > 128
        or not isinstance(ids, list)
        or not 1 <= len(ids) <= 500
        or any(type(pk) is not int or pk < 1 for pk in ids)
        or len(set(ids)) != len(ids)
    ):
        raise HttpError(422, "请填写姓名并选择1至500条不同的有效产出记录")
    facts = list(
        ProjectOutputFact.objects.filter(pk__in=ids, external_subject=source)
        .order_by("pk")
        .select_for_update()
    )
    if len(facts) != len(ids):
        raise HttpError(422, "所选产出记录不属于此人员")
    target = create_external_subject(name)
    ProjectOutputFact.objects.filter(pk__in=ids).update(external_subject=target)
    for project in Project.objects.filter(pk__in={f.project_id for f in facts}).order_by("pk"):
        refresh_external_participation(project)
    before = {
        "version": source.version,
        "identity_status": source.identity_status,
        "subject_type": source.subject_type,
    }
    source.version += 1
    source.identity_status = ExternalWorkSubject.IdentityStatus.UNVERIFIED
    if source.subject_type == ExternalWorkSubject.SubjectType.PART_TIME_PERSON:
        source.subject_type = ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON
    source.save(update_fields=["version", "identity_status", "subject_type", "updated_at"])
    _audit(
        actor,
        "split",
        source,
        before=before,
        after={
            "version": source.version,
            "identity_status": source.identity_status,
            "subject_type": source.subject_type,
            "target_subject_id": target.pk,
            "fact_ids": sorted(ids),
        },
        reason=reason,
    )
    return external_person_detail(actor, target.pk)


@authorization_read_scope
def external_people_reconcile_capabilities(actor, project_id):
    from modules.iam.services import active_person_id

    actor = _actor(actor)
    authorization = ProjectReadAuthorization(actor)
    project = project_for_actor(
        actor, project_id, authorization=authorization, include_members=True
    )
    direct_project_read = authorization.has_permission(
        actor, "annotation.view_project", owner_person_id=project.pm_id
    )
    actor_pid = active_person_id(actor)
    return {
        "can_reconcile": bool(direct_project_read and output_sync_allowed(actor, project)),
        "can_submit_part_time_exception": bool(
            direct_project_read and actor_pid is not None and project.pm_id == actor_pid
        ),
    }


def _digest(project):
    # Hash the complete persisted snapshot, including raw classification evidence and
    # amounts, without returning or auditing those sensitive fields.
    fact_fields = [field.attname for field in ProjectOutputFact._meta.concrete_fields]
    facts = list(
        ProjectOutputFact.objects.filter(project=project)
        .order_by("pk")
        .values(*fact_fields, "last_job__status")
    )
    sources = list(
        ExternalSourceIdentity.objects.filter(project=project)
        .order_by("pk")
        .values(
            "id",
            "external_subject_id",
            "version",
            "external_subject__version",
            "logical_source_id",
            "source_name",
            "source_identity_key",
        )
    )
    known_people = list(
        Person.objects.filter(employee_no__in={f["employee_no"] for f in facts if f["employee_no"]})
        .order_by("pk")
        .values("person_id", "employee_no")
    )
    return hashlib.sha256(
        json.dumps(
            [project.status, facts, sources, known_people], sort_keys=True, default=str
        ).encode()
    ).hexdigest()


@transaction.atomic
def reconcile_external_people(actor, project_id, data):
    actor = _actor(actor)
    apply = data.get("apply", False)
    # Preview is read-only; application rechecks fresh visibility and sync authority under lock.
    project = project_for_actor(actor, project_id, lock=apply)
    actor = _actor(actor)
    if not output_sync_allowed(actor, project):
        raise PermissionDenied
    digest = _digest(project)
    binding = {"actor_id": actor.pk, "project_id": project.pk, "digest": digest}
    if apply:
        try:
            preview = signing.loads(data.get("preview_token") or "", salt=PREVIEW_SALT, max_age=900)
        except signing.BadSignature:
            raise HttpError(409, "预览无效或已过期，请重新预览") from None
        if preview != binding:
            raise HttpError(409, "产出或身份关联已变化，请重新预览")
    try:
        result = merge_external_output_participation(project, apply=apply)
    except ProjectTableSourceError as error:
        if str(error) != "external_identity_reconciliation_required":
            raise
        raise HttpError(409, "来源身份存在歧义，请先人工核对后重新预览") from None
    if apply:
        record_business_operation(
            actor=actor,
            action="external_people.reconciled",
            object_type="external_people",
            object_id=project.pk,
            after={k: result[k] for k in ("project_id", "created", "linked", "skipped")},
        )
    return {k: result[k] for k in ("created", "linked", "skipped", "applied")} | {
        "preview_token": None if apply else signing.dumps(binding, salt=PREVIEW_SALT, compress=True)
    }
