"""One-shot resume extraction and admission carry-over owned by HR."""

from datetime import timedelta
from logging import getLogger

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from modules.audit.services import record_business_operation
from modules.integration import services as integration

from ..models import Candidate, CandidateSourceRecord, PendingOnboarding, Person, WorkExperienceJob
from .candidate_sample_supplement import lock_local_candidate_updates
from .employment_types import scheduling_employment_category
from .onboarding_registration_receipts import original_registered_person
from .work_experience_attachments import resolve_resume_text
from .work_experience_rules import InvalidExperienceFacts, summarize

logger = getLogger(__name__)
State = WorkExperienceJob.State


def _audit(job, action, *, person_id=None, reason=None):
    record_business_operation(
        actor=None,
        action="hr.work_experience_" + action,
        object_type="work_experience_job",
        object_id=job.pk,
        reason=job.reason if reason is None else reason,
        after={
            "executor": "system",
            "candidate_id": job.candidate_id,
            "person_id": person_id or job.person_id,
            "attachment_fingerprint": job.attachment_fingerprint,
            "state": job.state,
            "attempt": job.attempts,
            "retry_scheduled": job.available_at is not None,
        },
    )


def _candidate_in_flight(candidate):
    details = candidate.details
    training = details.get("local_training") or {}
    return (
        candidate.status == "ACTIVE"
        and details.get("first_day_status")
        not in {"淘汰", "培训中-淘汰", "退出", "岗前培训中放弃", "放弃到岗-未签到/失联", "已放弃"}
        and details.get("training_result")
        not in {
            "淘汰",
            "不通过",
            "已拒绝入职",
            "放弃入职",
            "培训中退出",
            "放弃到岗",
            "第一天退出",
        }
        and details.get("source_status") not in {"岗前培训后流失", "入项后淘汰/退出", "入职前流失"}
        and all(
            (training.get(day) or {}).get("outcome") != "eliminated" for day in ("day_1", "day_2")
        )
    )


def _person_in_scope(person, *, admitted=False):
    return (
        person.status == "ACTIVE"
        and person.person_type == "INTERNAL"
        and person.employment_status
        not in {Person.EmploymentStatus.LEFT, Person.EmploymentStatus.LEAVING}
        and (
            admitted
            or person.employment_status == Person.EmploymentStatus.EMPLOYED
            and scheduling_employment_category(person.employment_type) in {"FULL_TIME", "INTERN"}
        )
    )


def _onboarding_rows(candidate, *, lock):
    relation = Q(details__local_training_candidate_id=candidate.pk)
    if candidate.source_key:
        relation |= Q(details__formal_candidate_source=candidate.source_key)
    rows = PendingOnboarding.objects.filter(relation).order_by("pk")
    return list((rows.select_for_update() if lock else rows)[:2])


def _candidate_target(candidate, *, lock):
    from .formal_onboarding_registration import _stopped

    rows = _onboarding_rows(candidate, lock=lock)
    if not rows:
        return None, "onboarding_link_missing"
    if len(rows) != 1:
        return None, "onboarding_link_conflict"
    row = rows[0]
    details = row.details
    if details.get("local_training_candidate_id") != candidate.pk:
        return None, "onboarding_link_conflict"
    if stop := _stopped(row):
        return None, stop
    if not row.person_id:
        return None, "onboarding_pending"
    if details.get("formal_candidate_source"):
        if details[
            "formal_candidate_source"
        ] != candidate.source_key or not original_registered_person(row):
            return None, "onboarding_link_conflict"
    elif (
        not details.get("local_registered_at")
        or not details.get("recruitment_number")
        or details["recruitment_number"] != candidate.details.get("recruitment_number")
        or (
            candidate.details.get("local_training", {}).get("day_2", {}).get("onboarding_id")
            != row.pk
        )
    ):
        return None, "onboarding_link_conflict"
    people = Person.objects.select_for_update() if lock else Person.objects
    person = people.get(pk=row.person_id)
    return (person, "") if _person_in_scope(person, admitted=True) else (None, "person_ineligible")


_STOP_REASONS = {
    "exited",
    "abandoned",
    "hiring_declined",
    "training_terminated",
    "person_ineligible",
}


def _dispatch(job_id):
    from ..tasks import process_work_experience_task

    try:
        process_work_experience_task.delay(job_id)
    except Exception:
        # 提交已成功；由定时恢复任务补投。不记录 Broker 凭据或异常正文。
        logger.warning("work_experience_dispatch_failed job_id=%s", job_id)


def _queue(**subject):
    job, created = WorkExperienceJob.objects.get_or_create(
        **subject,
        defaults={"available_at": timezone.now()},
    )
    if created:
        transaction.on_commit(lambda: _dispatch(job.pk))
    return created


def schedule_candidate_work_experience(candidate_id):
    if settings.WORK_EXPERIENCE_ENABLED:
        return _queue(candidate_id=candidate_id)
    return False


def carry_candidate_work_experience(candidate, person_id):
    """Called after the official admission link is persisted, inside its HR transaction."""
    candidate.refresh_from_db(fields=["work_experience_summary", "status", "details"])
    if not candidate.work_experience_summary:
        return
    job = WorkExperienceJob.objects.filter(candidate=candidate, state=State.GENERATED).first()
    person, reason = _candidate_target(candidate, lock=True)
    if not _candidate_in_flight(candidate):
        reason = reason or "candidate_ineligible"
    if reason or person is None or person.pk != person_id:
        if job:
            _audit(job, "carried", person_id=person_id, reason=reason or "onboarding_link_conflict")
        return
    if not person.work_experience_summary:
        person.work_experience_summary = candidate.work_experience_summary
        person.save(update_fields=["work_experience_summary"])
        if job:
            _audit(job, "carried", person_id=person.pk, reason="")


def _finish(job, state, reason, *, person_id=None, retry=False):
    job.state = state
    job.reason = reason
    job.available_at = (
        timezone.now() + timedelta(seconds=settings.WORK_EXPERIENCE_RETRY_SECONDS)
        if retry and job.attempts <= settings.WORK_EXPERIENCE_MAX_RETRIES
        else None
    )
    job.save(update_fields=["state", "reason", "attempts", "available_at", "updated_at"])
    _audit(job, "processed", person_id=person_id)
    return state


@transaction.atomic
def _claim(job_id):
    lock_local_candidate_updates()
    now = timezone.now()
    job = (
        WorkExperienceJob.objects.select_for_update()
        .filter(pk=job_id, available_at__lte=now)
        .first()
    )
    if not job:
        return None
    if job.attempts > settings.WORK_EXPERIENCE_MAX_RETRIES:
        _finish(job, State.FAILED, "worker_lease_expired")
        return None
    job.attempts += 1
    if job.candidate_id:
        candidate = job.candidate
        person, reason = _candidate_target(candidate, lock=True)
        if not _candidate_in_flight(candidate) or reason in _STOP_REASONS:
            _finish(
                job, State.SKIPPED, reason if reason in _STOP_REASONS else "candidate_ineligible"
            )
            return None
        if candidate.work_experience_summary or person and person.work_experience_summary:
            _finish(job, State.SKIPPED, "summary_exists", person_id=person.pk if person else None)
            return None
    elif (
        not _person_in_scope(job.person, admitted=_verified_enrolled_person(job.person_id))
        or job.person.work_experience_summary
    ):
        _finish(
            job,
            State.SKIPPED,
            "summary_exists" if job.person.work_experience_summary else "person_ineligible",
        )
        return None
    job.state = State.RUNNING
    job.available_at = now + timedelta(
        seconds=max(
            600, 4 * (settings.WORK_EXPERIENCE_TIMEOUT + settings.WORK_EXPERIENCE_OCR_TIMEOUT)
        )
    )
    job.save(update_fields=["attempts", "state", "available_at", "updated_at"])
    return job


def _active_lease(job):
    return (
        WorkExperienceJob.objects.select_for_update()
        .filter(
            pk=job.pk,
            attempts=job.attempts,
            state=State.RUNNING,
        )
        .first()
    )


@transaction.atomic
def _pin_source(job, fingerprint):
    current = _active_lease(job)
    if current is None:
        return False
    if not current.attachment_fingerprint:
        current.attachment_fingerprint = fingerprint
        current.save(update_fields=["attachment_fingerprint", "updated_at"])
    return current.attachment_fingerprint == fingerprint


def _lookup(job):
    if job.person_id:
        if not job.person.employee_no:
            return None
        return integration.personnel_resume_source(
            job.person.employee_no, job.attachment_fingerprint
        )
    source = CandidateSourceRecord.objects.filter(candidate_id=job.candidate_id).first()
    if not source or source.disposition != CandidateSourceRecord.Disposition.INTERNAL:
        if job.attachment_fingerprint:
            raise integration.ResumeError("source_attachment_changed")
        return None
    return integration.candidate_resume_source(
        source.source,
        source.record_id,
        source.snapshot.get("resume_attachment"),
        job.attachment_fingerprint,
    )


@transaction.atomic
def _write_result(job, summary, *, error=None, skip=""):
    lock_local_candidate_updates()
    current = _active_lease(job)
    if current is None:
        return None
    candidate = None
    if current.candidate_id:
        candidate = Candidate.objects.select_for_update().get(pk=current.candidate_id)
        person, reason = _candidate_target(candidate, lock=True)
        if not _candidate_in_flight(candidate) or reason in _STOP_REASONS:
            return _finish(
                current,
                State.SKIPPED,
                reason if reason in _STOP_REASONS else "candidate_ineligible",
            )
    else:
        person = Person.objects.select_for_update().get(pk=current.person_id)
        reason = ""
        if not _person_in_scope(person, admitted=_verified_enrolled_person(person.pk)):
            return _finish(current, State.SKIPPED, "person_ineligible")
        if person.employee_no != job.person.employee_no:
            return _finish(current, State.SKIPPED, "source_identity_changed")
    person_id = person.pk if person else None
    if person and person.work_experience_summary or candidate and candidate.work_experience_summary:
        return _finish(current, State.SKIPPED, "summary_exists", person_id=person_id)
    if error:
        return _finish(
            current, State.FAILED, error.code, person_id=person_id, retry=error.retryable
        )
    if skip:
        return _finish(current, State.SKIPPED, skip, person_id=person_id)
    if summary:
        for owner in (candidate, person):
            if owner:
                owner.work_experience_summary = summary
                owner.save(update_fields=["work_experience_summary"])
        return _finish(current, State.GENERATED, reason, person_id=person_id)
    return _finish(current, State.EMPTY, reason or "no_supported_experience", person_id=person_id)


def _expected_owner_name(job):
    if job.person_id:
        return job.person.name or ""
    if job.candidate_id:
        details_name = (job.candidate.details or {}).get("name")
        if isinstance(details_name, str) and details_name.strip():
            return details_name.strip()
        source = CandidateSourceRecord.objects.filter(candidate_id=job.candidate_id).first()
        if source and isinstance((source.snapshot or {}).get("name"), str):
            return source.snapshot["name"].strip()
    return ""


@sensitive_variables()
def process_work_experience(job_id, *, provider=None, source_lookup=None):
    if not settings.WORK_EXPERIENCE_ENABLED or not (job := _claim(job_id)):
        return None
    try:
        source = (source_lookup or _lookup)(job)
        if source is None:
            return _write_result(job, None, skip="resume_missing")
        if not _pin_source(job, source.fingerprint):
            return None
        attachment = source.read()
        expected_name = _expected_owner_name(job)
        if provider is None:
            with integration.experience_provider() as configured:
                summary = _read_and_summarize(configured, attachment, expected_name=expected_name)
        else:
            summary = _read_and_summarize(provider, attachment, expected_name=expected_name)
    except integration.ResumeError as exc:
        return _write_result(job, None, error=exc)
    except InvalidExperienceFacts:
        error = integration.ResumeError("summary_invalid_response", retryable=True)
        return _write_result(job, None, error=error)
    return _write_result(job, summary)


@sensitive_variables()
def _read_and_summarize(provider, attachment, *, expected_name=""):
    text = resolve_resume_text(provider, attachment, expected_name=expected_name)
    return summarize(text, provider.extract_facts(text))


def _verified_enrolled_person(person_id):
    return any(
        original_registered_person(row) == person_id
        for row in PendingOnboarding.objects.filter(
            person_id=person_id, status="ACTIVE", details__has_key="formal_registration"
        )
    )


def _candidate_has_existing_work(person_id):
    source_keys = [
        row.details["formal_candidate_source"]
        for row in PendingOnboarding.objects.filter(
            person_id=person_id,
            status="ACTIVE",
            details__has_key="formal_candidate_source",
        )
        if original_registered_person(row) == person_id
    ]
    return (
        WorkExperienceJob.objects.filter(candidate__source_key__in=source_keys)
        .filter(Q(state__in=[State.GENERATED, State.EMPTY]) | Q(available_at__isnull=False))
        .exists()
    )


def backfill_work_experience_page(*, kind, after_id=0, limit=200):
    if not settings.WORK_EXPERIENCE_ENABLED:
        raise ValueError("work_experience_disabled")
    if kind == "person":
        records = (
            Person.objects.filter(
                pk__gt=after_id,
                status="ACTIVE",
                person_type="INTERNAL",
                employment_status=Person.EmploymentStatus.EMPLOYED,
            )
            .filter(Q(work_experience_summary__isnull=True) | Q(work_experience_summary=""))
            .exclude(employee_no__isnull=True)
            .exclude(employee_no="")
        )
    elif kind == "candidate":
        records = (
            Candidate.objects.filter(
                pk__gt=after_id,
                status="ACTIVE",
                formal_source__disposition=CandidateSourceRecord.Disposition.INTERNAL,
            )
            .select_related("formal_source")
            .filter(Q(work_experience_summary__isnull=True) | Q(work_experience_summary=""))
        )
    else:
        raise ValueError("work_experience_invalid_subject")
    page = list(records.order_by("pk")[:limit])
    scheduled = 0
    for row in page:
        if kind == "person":
            if _person_in_scope(row) and not _candidate_has_existing_work(row.pk):
                scheduled += _queue(person_id=row.pk)
        elif _candidate_in_flight(row):
            person, reason = _candidate_target(row, lock=False)
            if person:
                if not person.work_experience_summary and not _candidate_has_existing_work(
                    person.pk
                ):
                    scheduled += _queue(person_id=person.pk)
            elif reason not in _STOP_REASONS and row.formal_source.snapshot.get(
                "resume_attachment"
            ):
                scheduled += _queue(candidate_id=row.pk)
    return {
        "scanned": len(page),
        "scheduled": scheduled,
        "last_id": page[-1].pk if page else after_id,
    }


def recover_work_experience():
    if not settings.WORK_EXPERIENCE_ENABLED:
        return 0
    due_ids = list(
        WorkExperienceJob.objects.filter(available_at__lte=timezone.now())
        .order_by("available_at", "pk")
        .values_list("pk", flat=True)[:100]
    )
    for job_id in due_ids:
        transaction.on_commit(lambda pk=job_id: _dispatch(pk))
    return len(due_ids)
