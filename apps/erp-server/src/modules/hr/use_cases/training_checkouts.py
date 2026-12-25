"""One immutable personal checkout, followed by a verifiable candidate match."""

import hashlib
import re
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import Project
from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.audit.services import record_business_operation
from modules.organization import services as organization
from modules.organization.models import Organization

from ..models import Candidate, ProjectTrainingEnrollment, TrainingCheckout
from .candidate_sample_supplement import lock_local_candidate_updates
from .formal_candidate_intake import formal_training_scope_confirmed
from .project_training_periods import (
    locked_department_schedule,
    locked_schedule,
    training_permission,
)

BUSINESS_TZ = ZoneInfo("Asia/Shanghai")
LOCATIONS = ("金山大厦4108", "线上培训", "成都太平洋职场", "渝中挑花职场")
LANGUAGES = (
    "非小语种项目选此项",
    "韩语",
    "阿拉伯语",
    "印尼语",
    "西班牙语",
    "德语",
    "法语",
    "俄语",
    "意大利语",
    "葡萄牙语",
    "日语",
    "其他",
)


def checkout_identity_key(principal):
    if not isinstance(principal, dict) or not all(
        isinstance(principal.get(k), str) and principal[k]
        for k in ("app_id", "tenant_key", "open_id")
    ):
        raise HttpError(401, "请先使用本人飞书账号授权")
    return hashlib.sha256(
        "\0".join(principal[k] for k in ("app_id", "tenant_key", "open_id")).encode()
    ).hexdigest()


def normalized_phone(value):
    return re.sub(r"[\s()（）-]", "", str(value or "")).removeprefix("+86").removeprefix("0086")


def arrival_candidates(day):
    return Candidate.objects.filter(
        status="ACTIVE",
        details__arrival_date=day.isoformat(),
        formal_source__disposition="internal",
    ).filter(
        Q(details__personnel_type__isnull=True)
        | ~Q(details__personnel_type__in=["兼职", "兼职劳务"])
    )


def checkout_public_row(checkout):
    return {
        "id": checkout.public_id,
        "name": checkout.name,
        "phone": checkout.phone,
        "training_location": checkout.training_location,
        "intention": checkout.intention,
        "decline_reason": checkout.decline_reason,
        "language": checkout.language,
        "submitted_at": checkout.submitted_at,
        "match_state": checkout.match_state,
        "match_issue": checkout.match_issue,
    }


def own_training_checkout(principal):
    row = TrainingCheckout.objects.filter(identity_key=checkout_identity_key(principal)).first()
    return checkout_public_row(row) if row else None


def session_training_checkout(checkout_id):
    if not checkout_id:
        return None
    try:
        public_id = UUID(str(checkout_id))
    except (TypeError, ValueError):
        return None
    row = TrainingCheckout.objects.filter(public_id=public_id).first()
    return checkout_public_row(row) if row else None


def _match_issue(candidate):
    source = candidate.formal_source.snapshot
    if source.get("first_day_status") in {"通过", "淘汰"} or source.get("training_result") in {
        "通过",
        "淘汰",
    }:
        return "training_already_final"
    if (
        candidate.details.get("local_training")
        and candidate.details.get("training_flow") != "project_v1"
    ):
        return "legacy_training_exists"
    if candidate.details.get("training_result") in {"通过", "淘汰"} or candidate.details.get(
        "first_day_status"
    ) in {"通过", "淘汰", "岗前培训中放弃"}:
        return "training_already_final"
    if candidate.training_checkouts.filter(match_state="matched").exists():
        return "candidate_already_checked_out"
    if not (
        candidate.training_project_id or candidate.training_department_id
    ) or not formal_training_scope_confirmed(candidate):
        return "training_scope_unverified"
    if candidate.training_project_id:
        if (
            not Project.objects.filter(pk=candidate.training_project_id)
            .exclude(status__in=TERMINAL_PROJECT_STATUSES)
            .exists()
        ):
            return "project_unavailable"
        return ""
    if not Organization.objects.filter(
        pk=candidate.training_department_id,
        organization_type="DEPARTMENT",
        status="ACTIVE",
        deleted_at__isnull=True,
        company__status="ACTIVE",
        company__deleted_at__isnull=True,
    ).exists():
        return "department_unavailable"
    return ""


def _attach(checkout, candidate, *, actor=None, reason=""):
    from .training_effects import queue_training_writeback

    issue = _match_issue(candidate)
    if issue:
        checkout.match_issue = issue
        checkout.save(update_fields=["match_issue"])
        return False
    if candidate.training_project_id:
        # Serializes configuration changes with the lock point. The effective revision
        # is still selected at the original submission instant when HR resolves later.
        project = Project.objects.select_for_update().get(pk=candidate.training_project_id)
        if project.status in TERMINAL_PROJECT_STATUSES:
            checkout.match_issue = "project_unavailable"
            checkout.save(update_fields=["match_issue"])
            return False
        if checkout.intention == "participate":
            ProjectTrainingEnrollment.objects.create(
                candidate=candidate,
                checkout=checkout,
                project_id=candidate.training_project_id,
                department=None,
                **locked_schedule(candidate.training_project_id, checkout.submitted_at),
            )
            status = "培训中"
        else:
            status = "岗前培训中放弃"
    else:
        organization.lock_structure_mutation()
        department = (
            Organization.objects.select_for_update(of=("self",))
            .select_related("company")
            .filter(pk=candidate.training_department_id)
            .first()
        )
        if (
            department is None
            or department.organization_type != "DEPARTMENT"
            or department.status != "ACTIVE"
            or department.deleted_at is not None
            or department.company is None
            or department.company.status != "ACTIVE"
            or department.company.deleted_at is not None
        ):
            checkout.match_issue = "department_unavailable"
            checkout.save(update_fields=["match_issue"])
            return False
        if checkout.intention == "participate":
            ProjectTrainingEnrollment.objects.create(
                candidate=candidate,
                checkout=checkout,
                project=None,
                department=department,
                **locked_department_schedule(department, checkout.submitted_at),
            )
            status = "培训中"
        else:
            status = "岗前培训中放弃"
    checkout.candidate = candidate
    checkout.match_state = "matched"
    checkout.match_issue = ""
    checkout.resolved_by = actor
    checkout.resolved_at = timezone.now()
    checkout.resolution_reason = reason
    checkout.version += 1
    checkout.save()
    candidate.details = {
        **candidate.details,
        "training_flow": "project_v1",
        "first_day_status": status,
        "source_checkout_status": "已签退",
    }
    candidate.save(update_fields=["details", "updated_at"])
    queue_training_writeback(
        candidate,
        {"first_day_status": status, "source_checkout_status": "已签退"},
    )
    record_business_operation(
        actor=actor,
        action="training_checkout.matched",
        object_type="training_checkout",
        object_id=checkout.pk,
        after={
            "candidate_id": candidate.pk,
            "project_id": candidate.training_project_id,
            "department_id": candidate.training_department_id,
            "state": "matched",
            "version": checkout.version,
        },
        reason=reason,
    )
    return True


def _validated_checkout_fields(payload):
    name = payload["name"].strip()
    phone = normalized_phone(payload["phone"])
    reason = (payload.get("decline_reason") or "").strip()
    if not name or not re.fullmatch(r"\+?\d{6,20}", phone):
        raise HttpError(422, "请填写姓名和与面试登记一致的电话号码")
    if payload["training_location"] not in LOCATIONS or payload.get("language", "") not in (
        "",
        *LANGUAGES,
    ):
        raise HttpError(422, "请选择表单提供的培训地点和语言")
    if (
        payload["intention"] not in {"participate", "decline"}
        or payload["intention"] == "decline"
        and not reason
    ):
        raise HttpError(422, "放弃培训时请填写原因")
    return {
        "name": name,
        "phone": phone,
        "training_location": payload["training_location"],
        "intention": payload["intention"],
        "decline_reason": reason,
        "language": payload.get("language") or "",
    }


def _matching_arrival_candidates(business_date, name, phone):
    return [
        c
        for c in arrival_candidates(business_date)
        .select_for_update()
        .filter(details__name=name)
        .select_related("formal_source")
        if normalized_phone(c.details.get("phone") or "") == phone
    ]


@transaction.atomic
def submit_training_checkout(principal=None, **payload):
    if not settings.HR_ONBOARDING_ENABLED:
        raise HttpError(404, "新人签退尚未启用")
    now = timezone.now()
    business_date = now.astimezone(BUSINESS_TZ).date()
    fields = _validated_checkout_fields(payload)
    name, phone = fields["name"], fields["phone"]
    if principal is None:
        principal = {
            "app_id": "public_form",
            "tenant_key": business_date.isoformat(),
            "open_id": phone,
        }
        is_public_form = True
    else:
        is_public_form = False
    key = checkout_identity_key(principal)
    lock_local_candidate_updates()
    previous = TrainingCheckout.objects.filter(identity_key=key).first()
    if previous:
        return checkout_public_row(previous)
    candidates = _matching_arrival_candidates(business_date, name, phone)
    if is_public_form and len(candidates) == 1:
        existing_matched = (
            candidates[0]
            .training_checkouts.filter(match_state="matched")
            .order_by("-submitted_at")
            .first()
        )
        if existing_matched is not None:
            return checkout_public_row(existing_matched)
    try:
        with transaction.atomic():
            checkout = TrainingCheckout.objects.create(
                identity_key=key,
                identity_app_id=principal["app_id"],
                identity_tenant=principal["tenant_key"],
                identity_open_id=principal["open_id"],
                **fields,
                submitted_at=now,
                business_date=business_date,
            )
    except IntegrityError:
        return checkout_public_row(TrainingCheckout.objects.get(identity_key=key))
    if len(candidates) == 1:
        _attach(checkout, candidates[0])
    else:
        checkout.match_issue = "no_unique_match" if candidates else "candidate_not_found"
        checkout.save(update_fields=["match_issue"])
    record_business_operation(
        actor=None,
        action="training_checkout.submitted",
        object_type="training_checkout",
        object_id=checkout.pk,
        after={
            "state": checkout.match_state,
            "candidate_id": checkout.candidate_id,
            "version": checkout.version,
        },
    )
    return checkout_public_row(checkout)


@transaction.atomic
def update_pending_training_checkout(*, checkout_id=None, principal=None, **payload):
    if not settings.HR_ONBOARDING_ENABLED:
        raise HttpError(404, "新人签退尚未启用")
    fields = _validated_checkout_fields(payload)
    name, phone = fields["name"], fields["phone"]
    lock_local_candidate_updates()
    checkout = None
    if checkout_id:
        try:
            uid = UUID(str(checkout_id))
        except ValueError:
            uid = None
        if uid is not None:
            checkout = TrainingCheckout.objects.select_for_update().filter(public_id=uid).first()
    if checkout is None and principal is not None:
        key = checkout_identity_key(principal)
        checkout = TrainingCheckout.objects.select_for_update().filter(identity_key=key).first()
    if checkout is None:
        raise HttpError(404, "未找到待核对的签退提交")
    if checkout.match_state != "pending" or checkout.candidate_id is not None:
        raise HttpError(409, "已关联候选人的签退记录不可修改")
    update_fields = [
        "name",
        "phone",
        "training_location",
        "intention",
        "decline_reason",
        "language",
        "match_issue",
        "version",
    ]
    if checkout.identity_app_id == "public_form":
        new_key = checkout_identity_key(
            {
                "app_id": "public_form",
                "tenant_key": checkout.identity_tenant,
                "open_id": phone,
            }
        )
        if (
            new_key != checkout.identity_key
            and TrainingCheckout.objects.filter(identity_key=new_key)
            .exclude(pk=checkout.pk)
            .exists()
        ):
            raise HttpError(409, "该手机号今日已提交过签退")
        checkout.identity_key = new_key
        checkout.identity_open_id = phone
        update_fields.extend(["identity_key", "identity_open_id"])
    for key, value in fields.items():
        setattr(checkout, key, value)
    checkout.match_issue = ""
    checkout.version += 1
    checkout.save(update_fields=update_fields)
    candidates = _matching_arrival_candidates(checkout.business_date, name, phone)
    if len(candidates) == 1:
        _attach(checkout, candidates[0])
    else:
        checkout.match_issue = "no_unique_match" if candidates else "candidate_not_found"
        checkout.save(update_fields=["match_issue"])
    record_business_operation(
        actor=None,
        action="training_checkout.updated",
        object_type="training_checkout",
        object_id=checkout.pk,
        after={
            "state": checkout.match_state,
            "candidate_id": checkout.candidate_id,
            "version": checkout.version,
        },
    )
    return checkout_public_row(checkout)


@transaction.atomic
def resolve_training_checkout(actor, checkout_id, *, candidate_id, expected_version, reason):
    if not training_permission(actor, "hr.review_training_checkout"):
        raise PermissionDenied
    reason = reason.strip()
    if not reason:
        raise HttpError(422, "请填写人员、到岗日期和实际参训项目的核对依据")
    from .formal_candidate_queries import _candidate_query

    lock_local_candidate_updates()
    checkout = TrainingCheckout.objects.select_for_update().filter(public_id=checkout_id).first()
    if checkout is None:
        raise HttpError(404, "未找到签退提交")
    rows, _ = _candidate_query(actor)
    candidate = (
        rows.select_for_update(of=("self",))
        .filter(pk=candidate_id, formal_source__disposition="internal")
        .first()
    )
    if candidate is None:
        raise PermissionDenied
    if checkout.match_state == "matched":
        if checkout.candidate_id == candidate_id:
            return _checkout_row(checkout, actor)
        raise HttpError(409, "该签退已关联候选人")
    if expected_version != checkout.version:
        raise HttpError(409, "签退核对状态已变化，请刷新")
    if not _attach(checkout, candidate, actor=actor, reason=reason):
        raise HttpError(409, "候选人项目、历史培训或签退事实需先核对")
    return _checkout_row(checkout, actor)


def _checkout_row(checkout, actor):
    candidate = checkout.candidate
    writeback = candidate.training_writebacks.order_by("-revision").first() if candidate else None
    return {
        **checkout_public_row(checkout),
        "version": checkout.version,
        "candidate_id": checkout.candidate_id,
        "writeback_state": writeback.state if writeback else None,
        "can_retry_writeback": bool(
            writeback
            and writeback.state in {"failed", "blocked"}
            and training_permission(actor, "hr.review_training_checkout")
        ),
        "work_location": candidate.details.get("work_location") if candidate else None,
        "project": candidate.details.get("project") if candidate else None,
        "group_link": candidate.formal_source.snapshot.get("group_link")
        if candidate and hasattr(candidate, "formal_source")
        else None,
    }


def training_checkout_page(
    actor,
    *,
    page=1,
    page_size=20,
    q="",
    submitted_from=None,
    submitted_to=None,
    intention="",
    match_state="",
    project="",
    training_location="",
):
    from .formal_candidate_queries import _candidate_query

    if page < 1 or not 1 <= page_size <= 100:
        raise HttpError(422, "分页参数无效")
    if submitted_from and submitted_to and submitted_from > submitted_to:
        raise HttpError(422, "提交日期起点不能晚于终点")
    intention_val = (intention or "").strip()
    if intention_val and intention_val not in {"participate", "decline"}:
        raise HttpError(422, "无效的培训意向筛选")
    match_val = (match_state or "").strip()
    if match_val and match_val not in {"matched", "pending"}:
        raise HttpError(422, "无效的关联结果筛选")

    rows, scope = _candidate_query(actor)
    checkouts = TrainingCheckout.objects.filter(candidate_id__in=rows.values("pk"))
    if scope is None and training_permission(actor, "hr.review_training_checkout"):
        checkouts = TrainingCheckout.objects.filter(
            Q(candidate_id__in=rows.values("pk")) | Q(candidate__isnull=True)
        )

    option_rows = list(checkouts.values_list("candidate__details__project", "training_location"))
    projects = sorted({p for p, _ in option_rows if isinstance(p, str) and p.strip()})
    locations = sorted({loc for _, loc in option_rows if isinstance(loc, str) and loc.strip()})

    term = (q or "").strip()
    if term:
        checkouts = checkouts.filter(Q(name__icontains=term) | Q(phone__icontains=term))
    if submitted_from:
        checkouts = checkouts.filter(business_date__gte=submitted_from)
    if submitted_to:
        checkouts = checkouts.filter(business_date__lte=submitted_to)
    if intention_val:
        checkouts = checkouts.filter(intention=intention_val)
    if match_val:
        checkouts = checkouts.filter(match_state=match_val)
    project_val = (project or "").strip()
    if project_val:
        checkouts = checkouts.filter(candidate__details__project=project_val)
    location_val = (training_location or "").strip()
    if location_val:
        checkouts = checkouts.filter(training_location=location_val)

    return {
        "total": checkouts.count(),
        "can_resolve": training_permission(actor, "hr.review_training_checkout"),
        "filter_options": {
            "projects": projects,
            "training_locations": locations,
        },
        "items": [
            _checkout_row(row, actor)
            for row in checkouts.select_related("candidate__formal_source").order_by(
                "-submitted_at", "-pk"
            )[(page - 1) * page_size : page * page_size]
        ],
    }


def arrival_candidate_page(
    actor,
    *,
    day=None,
    unsigned=False,
    q="",
    project="",
    recruiter="",
    first_day_status="",
):
    from .formal_candidate_queries import _candidate_query

    if day is None:
        day = timezone.now().astimezone(BUSINESS_TZ).date()
    rows, _ = _candidate_query(actor)
    rows = rows.filter(pk__in=arrival_candidates(day).values("pk"))
    if unsigned:
        rows = rows.exclude(training_checkouts__match_state="matched")

    option_rows = list(
        rows.values_list("details__project", "details__recruiter", "details__first_day_status")
    )
    projects = sorted({p for p, _, _ in option_rows if isinstance(p, str) and p.strip()})
    recruiters = sorted({r for _, r, _ in option_rows if isinstance(r, str) and r.strip()})
    statuses = sorted(
        {(s.strip() if isinstance(s, str) and s.strip() else "待确定") for _, _, s in option_rows}
    )

    term = (q or "").strip()
    if term:
        rows = rows.filter(
            Q(details__name__icontains=term)
            | Q(details__role__icontains=term)
            | Q(details__recruitment_number__icontains=term)
        )
    project_val = (project or "").strip()
    if project_val:
        rows = rows.filter(details__project=project_val)
    recruiter_val = (recruiter or "").strip()
    if recruiter_val:
        rows = rows.filter(details__recruiter=recruiter_val)
    status_val = (first_day_status or "").strip()
    if status_val:
        if status_val in {"待确定", "__empty__"}:
            rows = rows.filter(
                Q(details__first_day_status="待确定")
                | Q(details__first_day_status="")
                | Q(details__first_day_status__isnull=True)
            )
        else:
            rows = rows.filter(details__first_day_status=status_val)

    items = [
        {
            "id": c.pk,
            "name": c.details.get("name"),
            "recruitment_number": c.details.get("recruitment_number"),
            "project": c.details.get("project"),
            "project_owner": c.formal_source.snapshot.get("project_owner"),
            "recruiter": c.details.get("recruiter"),
            "role": c.details.get("role"),
            "arrival_date": c.details.get("arrival_date"),
            "first_day_status": c.details.get("first_day_status"),
        }
        for c in rows.select_related("formal_source").order_by("pk")
    ]
    return {
        "day": day,
        "total": len(items),
        "filter_options": {
            "projects": projects,
            "recruiters": recruiters,
            "first_day_statuses": statuses,
        },
        "items": items,
    }
