"""One daily Feishu card per recipient. Original notices remain the delivery receipts."""

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
from functools import cache

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.iam.services import active_person_id, authorization_read_scope
from modules.integration import services as integration

from ..models import (
    PersonnelOutputCase,
    PersonnelOutputObservation,
    PersonnelScheduleDigest,
    PersonnelScheduleEvent,
    PersonnelScheduleNotice,
)
from ..project_roles import is_project_operator
from .personnel_notices import (
    CROSS_PROJECT_HOURS_ACTION,
    DIGEST_ACTIONS,
    LABELS,
    _absolute_entry,
    _hours_notice_case,
    _hours_recipient_allowed,
    _notice_users,
    coordinator_ids,
    hours_recipients,
    prepare_schedule_notices,
)
from .personnel_reconciliation import (
    CROSS_PROJECT_HOURS,
    _case_result,
    can_read_personnel_output_case,
    case_group_key,
    review_cases,
)
from .personnel_scheduling_access import personnel_schedule_project
from .personnel_scheduling_state import BUSINESS_ZONE
from .personnel_todos import coordination_allowed

SEND_TIME = time(9)
UNKNOWN = "DELIVERY_UNCONFIRMED"
RETRYABLE = Q(status="PENDING") | Q(status="FAILED", attempts__lt=4) & ~Q(error_code=UNKNOWN)


def prepare_daily_digests(now):
    # If a worker disappeared after beginning the external send, we cannot
    # know whether Feishu accepted it. Never roll it into a second day's card.
    with transaction.atomic():
        for digest in PersonnelScheduleDigest.objects.select_for_update(skip_locked=True).filter(
            status="SENDING", queued_at__lte=now - timedelta(minutes=30)
        ):
            notices = _locked_members(digest, manual=True)
            digest.status, digest.error_code = "FAILED", UNKNOWN
            digest.attempts += 1
            _record_delivery(digest, notices, {n.pk for n in notices})
    local = now.astimezone(BUSINESS_ZONE)
    if local.time() < SEND_TIME:
        return PersonnelScheduleDigest.objects.none()
    day = local.date()
    cutoff = datetime.combine(day, SEND_TIME, BUSINESS_ZONE)
    # An interrupted day rolls its unsent members forward. A late worker checks
    # the date under the same digest lock and cannot send yesterday's card.
    with transaction.atomic():
        stale = list(
            PersonnelScheduleDigest.objects.select_for_update()
            .filter(RETRYABLE, business_day__lt=day)
            .values_list("pk", flat=True)
        )
        if stale:
            PersonnelScheduleNotice.objects.filter(RETRYABLE, digest_id__in=stale).update(
                digest=None
            )
            PersonnelScheduleDigest.objects.filter(pk__in=stale).update(
                status="CANCELLED", queued_at=None
            )
    pending = PersonnelScheduleNotice.objects.filter(
        RETRYABLE,
        event__action__in=DIGEST_ACTIONS,
        digest__isnull=True,
        event__created_at__lte=cutoff,
    )
    today = PersonnelScheduleDigest.objects.filter(business_day=day)
    for person_id in (
        pending.exclude(person_id__in=today.values("person_id"))
        .values_list("person_id", flat=True)
        .distinct()
    ):
        with transaction.atomic():
            digest, created = PersonnelScheduleDigest.objects.get_or_create(
                person_id=person_id, business_day=day
            )
            if created:
                pending.filter(person_id=person_id).update(digest=digest, queued_at=None)
    return today.exclude(error_code=UNKNOWN).filter(
        pk__in=PersonnelScheduleNotice.objects.filter(RETRYABLE, digest__business_day=day).values(
            "digest_id"
        )
    )


@authorization_read_scope
def _live_reviews(actor, notices, project_id=None):
    """Recheck both the original distribution rules and current case read rights."""
    person_id = active_person_id(actor)
    if not person_id:
        return {}
    candidates = defaultdict(list)
    for notice in notices:
        if notice.person_id == person_id:
            candidates[notice.event.payload.get("case_id")].append(notice)
    cases = (
        PersonnelOutputCase.objects.filter(pk__in=candidates, closed_at__isnull=True)
        .select_related("project")
        .prefetch_related("project__role_assignments")
    )
    if project_id:
        cases = cases.filter(project_id=project_id)

    @cache
    def reads_project(pk):
        try:
            personnel_schedule_project(actor, pk, None, "read")
        except PermissionDenied:
            return False
        return True

    coordinator = coordination_allowed(actor)
    results = {}
    for case in review_cases(cases):
        if case.reason == CROSS_PROJECT_HOURS:
            if not _hours_recipient_allowed(actor, person_id, case):
                continue
        else:
            project = case.project
            operator = is_project_operator(project, person_id)
            assigned = person_id == case.using_pm_id
            fallback = not (
                case.using_pm_id
                or project.pm_id
                or any(role.role == "PA" for role in project.role_assignments.all())
            )
            if not (operator or assigned or (fallback and coordinator)):
                continue
            if not reads_project(project.pk) and not (
                assigned and can_read_personnel_output_case(actor, case)
            ):
                continue
        result = _case_result(case, defer_history=True)
        if result["status"] == "CLOSED":
            continue
        for notice in candidates[case.pk]:
            data = notice.event.payload
            if (
                notice.event.action == case.reason.lower()
                and notice.event.action in DIGEST_ACTIONS
                and data.get("project_id") == case.project_id
                and data.get("person_id") == case.person_id
            ):
                results[notice.pk] = result
    return results


def digest_reviews(actor, digest_id, project_id):
    digest = PersonnelScheduleDigest.objects.filter(
        pk=digest_id, person_id=active_person_id(actor), status="SENT"
    ).first()
    if digest is None:
        raise HttpError(404, "日报不存在")
    notices = digest.notices.filter(status="SENT").select_related("event")
    live = _live_reviews(actor, notices, project_id)
    return list({result["case_id"]: result for result in live.values()}.values())


def _card(digest, reviews):
    people = {r["person_id"] for r in reviews if r["person_id"] is not None}
    projects = {r["project_id"] for r in reviews}
    groups = {
        case_group_key(r["person_id"], r["reason"], r["case_id"]): r["reason"] for r in reviews
    }
    counts = Counter(groups.values())
    lines = [
        f"待核实 **{len(people)} 人** · **{len(projects)} 个项目** · **{len(groups)} 条问题**",
        "",
        *[
            f"• {LABELS[reason.lower()].split('，')[0]}　**{count} 条**"
            for reason, count in sorted(counts.items())
        ],
    ]
    return {
        "header": {
            "template": "orange",
            "title": {"tag": "plain_text", "content": f"人员异常日报 · {digest.business_day}"},
        },
        "elements": [
            {"tag": "markdown", "content": "\n".join(lines)},
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "type": "primary",
                        "text": {"tag": "plain_text", "content": "查看待核实列表"},
                        "url": _absolute_entry(f"/project-people?view=cases&digest_id={digest.pk}"),
                    }
                ],
            },
        ],
    }


def _refresh_hours_routes(notices):
    # Re-evaluate the date PM first. If the routing changed, the newly
    # authorized recipient joins their own batch, never this card.
    coordinators = cache(coordinator_ids)
    superseded = set()
    for notice in notices:
        event = notice.event
        if event.action != CROSS_PROJECT_HOURS_ACTION:
            continue
        case = _hours_notice_case(event)
        if not case or case.closed_at:
            superseded.add(notice.pk)
            continue
        recipients = hours_recipients(case, coordinators)
        if notice.person_id in recipients:
            continue
        superseded.add(notice.pk)
        if recipients:
            prepare_schedule_notices(event, system=True, coordinators=coordinators)
        else:
            event.delivery_status = "PENDING"
            event.save(update_fields=["delivery_status"])
    return superseded


def _record_delivery(digest, notices, live):
    valid = PersonnelScheduleNotice.objects.filter(pk__in=live)
    changed = {n.event_id for n in notices}
    PersonnelScheduleNotice.objects.filter(
        pk__in=[n.pk for n in notices if n.pk not in live]
    ).update(status="CANCELLED", error_code="")
    if live:
        valid.update(status=digest.status, attempts=F("attempts") + 1, error_code=digest.error_code)
    states = defaultdict(set)
    for pk, status in PersonnelScheduleNotice.objects.filter(event_id__in=changed).values_list(
        "event_id", "status"
    ):
        states[pk].add(status)
    events = []
    for event in PersonnelScheduleEvent.objects.filter(pk__in=changed):
        status = states[event.pk]
        if event.delivery_status == "PENDING" and status == {"CANCELLED"}:
            continue
        event.delivery_status = (
            "FAILED" if "FAILED" in status else "READY" if "PENDING" in status else "COMPLETE"
        )
        events.append(event)
    PersonnelScheduleEvent.objects.bulk_update(events, ["delivery_status"])
    PersonnelScheduleEvent.objects.filter(
        pk__in=[n.event_id for n in notices if n.pk in live]
    ).update(attempts=F("attempts") + 1)
    digest.queued_at = None
    digest.save(update_fields=["status", "attempts", "error_code", "sent_at", "queued_at"])


def _locked_members(digest, *, manual):
    members = digest.notices.filter(status__in=["PENDING", "FAILED"])
    if not manual:
        members = members.filter(RETRYABLE)
    return list(
        members.select_related("event").order_by("event_id").select_for_update(of=("event",))
    )


@transaction.atomic
def digest_publish_failed(pk, attempt, claimed_at, error):
    digest = (
        PersonnelScheduleDigest.objects.select_for_update()
        .filter(pk=pk, queued_at=claimed_at, attempts=attempt, status__in=["PENDING", "FAILED"])
        .first()
    )
    if digest:
        notices = _locked_members(digest, manual=False)
        digest.status, digest.error_code = "FAILED", error
        digest.attempts += 1
        _record_delivery(digest, notices, {n.pk for n in notices})


def deliver_personnel_digest(digest_id, *, attempt=None, manual_retry=False):
    # Commit the send claim separately. A rollback after a successful HTTP
    # call then leaves a recoverable unknown result, never a fresh PENDING.
    with transaction.atomic():
        digest = PersonnelScheduleDigest.objects.select_for_update().get(pk=digest_id)
        if digest.status not in {"PENDING", "FAILED"}:
            return digest.status
        if not manual_retry and (
            digest.attempts >= 4
            or digest.error_code == UNKNOWN
            or attempt != digest.attempts
            or not digest.queued_at
        ):
            return digest.status
        now = timezone.now()
        local = now.astimezone(BUSINESS_ZONE)
        if (
            digest.business_day != local.date()
            or local.time() < SEND_TIME
            or not settings.PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED
        ):
            return digest.status
        digest.status, digest.queued_at = "SENDING", now
        digest.save(update_fields=["status", "queued_at"])
    return _send_claimed_digest(digest_id, manual_retry)


@transaction.atomic
def _send_claimed_digest(digest_id, manual_retry):
    digest = PersonnelScheduleDigest.objects.select_for_update().get(pk=digest_id)
    if digest.status != "SENDING":
        return digest.status
    notices = _locked_members(digest, manual=manual_retry)
    actor = _notice_users().filter(userpersonlink__person_id=digest.person_id).first()
    superseded = _refresh_hours_routes(notices)
    current = [n for n in notices if n.pk not in superseded]
    live = _live_reviews(actor, current) if actor else {}
    # Output revisions are published before the asynchronous recheck relinks
    # them. Missing evidence in that interval does not resolve an open case.
    waiting = {n.event.payload.get("case_id") for n in current if n.pk not in live}
    if waiting:
        revisions = PersonnelOutputObservation.objects.filter(current=True, processed=False).values(
            "source_key"
        )
        pending = set(
            PersonnelOutputCase.objects.filter(
                pk__in=waiting,
                closed_at__isnull=True,
                observations__current=False,
                observations__source_key__in=revisions,
            ).values_list("pk", flat=True)
        )
        deferred = [n.pk for n in notices if n.event.payload.get("case_id") in pending]
        if deferred:
            if not live:
                digest.status, digest.queued_at = "PENDING", None
                digest.save(update_fields=["status", "queued_at"])
                return digest.status
            digest.notices.filter(pk__in=deferred).update(digest=None)
            notices = [n for n in notices if n.pk not in deferred]
    digest.error_code = ""
    if live:
        digest.attempts += 1
        try:
            integration.send_personnel_schedule_digest(
                digest.person_id,
                _card(digest, live.values()),
                message_key=f"personnel-digest:{digest.person_id}:{digest.business_day}",
            )
        except integration.PersonnelDeliveryUnconfirmed:
            digest.status, digest.error_code = "FAILED", UNKNOWN
        except Exception as exc:
            digest.status, digest.error_code = "FAILED", type(exc).__name__[:64]
        else:
            digest.status, digest.sent_at = "SENT", timezone.now()
    else:
        digest.status = "CANCELLED"
    _record_delivery(digest, notices, live)
    return digest.status


def retry_digest_notice(notice):
    if (
        notice.digest_id
        and notice.digest.business_day == timezone.now().astimezone(BUSINESS_ZONE).date()
    ):
        status = deliver_personnel_digest(notice.digest_id, manual_retry=True)
        if status not in {"SENT", "CANCELLED"}:
            return
    # A newer member may have succeeded after this notice hit its retry limit.
    # Only still-failed members can rejoin the next day, never a second card today.
    PersonnelScheduleNotice.objects.filter(
        pk=notice.pk, status="FAILED", digest_id=notice.digest_id
    ).update(digest=None, status="PENDING", queued_at=None, error_code="")
