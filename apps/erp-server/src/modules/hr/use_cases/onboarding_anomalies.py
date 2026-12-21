"""入职清单异常与内部待办的本地闭环。"""

from calendar import monthrange
from datetime import date
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.types import TERMINAL_PROJECT_STATUSES
from modules.approval import services as approval
from modules.audit.services import record_business_operation
from modules.iam import services as iam
from modules.iam.models import User, UserPersonLink

from ..models import Candidate, OnboardingAnomaly, OnboardingAnomalyDispatch, PendingOnboarding
from .local_onboarding_account import _visible_local_onboarding
from .onboarding_access import authorize_onboarding_action, permits_onboarding_action

BJ = ZoneInfo("Asia/Shanghai")
TODO_TYPE = "HR_ONBOARDING_FOLLOWUP"


def _regular_reminder_dates(year: int, month: int) -> set[date]:
    last_day = monthrange(year, month)[1]
    return {date(year, month, min(day, last_day)) for day in (5, 10, 15, 20, 30)}


def reminder_dates(year: int, month: int) -> set[date]:
    return _regular_reminder_dates(year, month) | {date(year, month, day) for day in range(10, 16)}


def _priority(day: date, kind: str) -> bool:
    return 10 <= day.day <= 15 and kind in {
        OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE,
    }


def _fact(kind: str, row: dict) -> tuple[str, str]:
    if kind == OnboardingAnomaly.Kind.INTENT_UNCONFIRMED:
        resolved = row.get("hiring_intent") in {"CONFIRMED", "DECLINED"} or row.get(
            "hiring_confirmed"
        )
        return (
            (OnboardingAnomaly.State.RESOLVED, "")
            if resolved
            else (OnboardingAnomaly.State.OPEN, "请跟进入职意愿并由人事确认")
        )
    if kind == OnboardingAnomaly.Kind.ACCOUNT_UNACTIVATED:
        account = row["account"]
        if account.get("status") == "activated":
            return OnboardingAnomaly.State.RESOLVED, ""
        if row.get("account_request", {}).get("state") in {"unknown", "review"}:
            return OnboardingAnomaly.State.NEEDS_REVIEW, "企业账号读取结果待核对"
        if account.get("activation_state") == "review":
            return OnboardingAnomaly.State.NEEDS_REVIEW, "企业账号激活状态待核对"
        return OnboardingAnomaly.State.OPEN, "企业账号尚未激活"
    if kind == OnboardingAnomaly.Kind.CONTRACT_UNSIGNED:
        if row.get("contract_status") == "signed":
            return OnboardingAnomaly.State.RESOLVED, ""
        if row.get("contract_status") == "unknown":
            return OnboardingAnomaly.State.NEEDS_REVIEW, "合同签署结果待核对"
        return OnboardingAnomaly.State.OPEN, "合同尚未取得有效签署结果"
    material = row.get("material_check") or {}
    if material.get("state") == "COMPLETE":
        return OnboardingAnomaly.State.RESOLVED, ""
    if material.get("state") in {"REVIEW", "UNLINKED", "SUBMITTED"}:
        return OnboardingAnomaly.State.NEEDS_REVIEW, "入职资料关联或完整性待核对"
    return OnboardingAnomaly.State.OPEN, "入职资料存在缺失项"


def _target_user(user: User | None) -> tuple[User | None, str]:
    if user is None:
        return None, "未配置接收人"
    if not user.is_active:
        return None, "接收账号已停用"
    if (
        user.is_integration_principal
        or iam.interactive_login_forbidden(user.pk)
        or iam.person_access_ended(user.pk)
    ):
        return None, "接收账号不能办理交互业务"
    if not permits_onboarding_action(user, "hr.view_pendingonboarding"):
        return None, "接收账号没有查看入职清单权限"
    if not permits_onboarding_action(user, "hr.change_pendingonboarding"):
        return None, "接收账号没有办理入职清单权限"
    return user, ""


def _hr_target() -> tuple[str, User | None, str]:
    configured = getattr(settings, "HR_ONBOARDING_BUSINESS_OWNER_USER_ID", None)
    if not configured:
        return "hr:unconfigured", None, "未配置人事业务负责人"
    user = User.objects.filter(pk=configured).first()
    user, reason = _target_user(user)
    return f"hr:{configured}", user, reason


def _business_recipient(candidate: Candidate) -> list[tuple[str, str, User | None, str]]:
    project = candidate.training_project
    if project is not None:
        if project.status in TERMINAL_PROJECT_STATUSES:
            key, user, reason = _hr_target()
            return [
                (
                    OnboardingAnomaly.RecipientRole.HR,
                    key,
                    user,
                    f"项目已结束，转交人事；{reason}",
                )
            ]
        person_id = project.pm_id
        links = list(
            UserPersonLink.objects.filter(person_id=person_id, user__is_active=True).select_related(
                "user"
            )
        )
        if len(links) != 1:
            return [
                (
                    OnboardingAnomaly.RecipientRole.PROJECT_MANAGER,
                    f"project-manager:{person_id}",
                    None,
                    "项目经理账号缺失或存在多值冲突",
                )
            ]
        user, reason = _target_user(links[0].user)
        key = f"user:{user.pk if user else links[0].user.pk}"
        return [(OnboardingAnomaly.RecipientRole.PROJECT_MANAGER, key, user, reason)]
    department = candidate.training_department
    if department is not None:
        user, reason = _target_user(department.manager_user)
        key = f"department-manager:{department.pk}"
        return [(OnboardingAnomaly.RecipientRole.DEPARTMENT_MANAGER, key, user, reason)]
    key, user, reason = _hr_target()
    return [(OnboardingAnomaly.RecipientRole.HR, key, user, reason or "候选人未关联项目或部门")]


def _recipients(candidate: Candidate) -> list[tuple[str, str, User | None, str]]:
    key, user, reason = _hr_target()
    recipients = [(OnboardingAnomaly.RecipientRole.HR, key, user, reason)]
    targets = {user.pk if user else key}
    for recipient in _business_recipient(candidate):
        target = recipient[2].pk if recipient[2] else recipient[1]
        if target not in targets:
            recipients.append(recipient)
            targets.add(target)
    return recipients


def _row_candidate(row: PendingOnboarding) -> Candidate | None:
    try:
        candidate_id = int(row.details.get("local_training_candidate_id"))
    except (TypeError, ValueError):
        return None
    return (
        Candidate.objects.select_related("training_project", "training_department")
        .filter(pk=candidate_id)
        .first()
    )


def _write_anomaly(row, kind, recipient, state, reason, run_date, priority, handoff_basis):
    role, key, user, recipient_reason = recipient
    combined_reason = "; ".join(item for item in (reason, recipient_reason) if item)
    defaults = {
        "state": state,
        "recipient_role": role,
        "recipient_user": user,
        "priority": priority,
        "reason": combined_reason,
        "handoff_basis": handoff_basis,
        "resolved_at": timezone.now() if state == OnboardingAnomaly.State.RESOLVED else None,
    }
    try:
        with transaction.atomic():
            anomaly, created = OnboardingAnomaly.objects.select_for_update().get_or_create(
                onboarding=row,
                kind=kind,
                recipient_key=key,
                reminder_date=run_date,
                defaults=defaults,
            )
            if not created:
                for field, value in defaults.items():
                    setattr(anomaly, field, value)
                anomaly.save(update_fields=[*defaults, "evaluated_at"])
            _sync_dispatch(anomaly, recipient_key=key, recipient_user=user, state=state)
    except IntegrityError:
        anomaly = OnboardingAnomaly.objects.get(
            onboarding=row, kind=kind, recipient_key=key, reminder_date=run_date
        )
        created = False
    record_business_operation(
        actor=None,
        action="onboarding.anomaly_evaluated",
        object_type="onboarding_anomaly",
        object_id=anomaly.pk,
        after={"state": state, "kind": kind, "recipient_key": key, "created": created},
    )
    return anomaly


@transaction.atomic
def _sync_dispatch(anomaly, *, recipient_key, recipient_user, state, handled_by=None):
    """Keep the local reminder outbox aligned without claiming external delivery."""
    if state == OnboardingAnomaly.State.RESOLVED:
        dispatch_state = OnboardingAnomalyDispatch.State.NOT_REQUIRED
        failure_reason = "异常已解决，无需发送提醒"
        sent_at = None
    elif recipient_user is None:
        dispatch_state = OnboardingAnomalyDispatch.State.BLOCKED
        failure_reason = "接收人缺失、停用或没有办理权限"
        sent_at = None
    else:
        dispatch_state = OnboardingAnomalyDispatch.State.QUEUED
        failure_reason = ""
        sent_at = None
    dispatch, created = OnboardingAnomalyDispatch.objects.select_for_update().get_or_create(
        anomaly=anomaly,
        channel=OnboardingAnomalyDispatch.Channel.INTERNAL_TODO,
        recipient_key=recipient_key,
        defaults={
            "recipient_user": recipient_user,
            "state": dispatch_state,
            "sent_at": sent_at,
            "failure_reason": failure_reason,
        },
    )
    if not created:
        dispatch.recipient_user = recipient_user
        # A rescan is a reconciliation pass.  It may update ownership or a
        # newly observed failure, but it must not turn a successfully sent
        # reminder back into a queued item.  A resolved anomaly is the one
        # deliberate terminal transition that clears the delivery timestamp.
        if (
            dispatch.state == OnboardingAnomalyDispatch.State.SENT
            and state != OnboardingAnomaly.State.RESOLVED
        ):
            dispatch.failure_reason = failure_reason
            dispatch.save(update_fields=["recipient_user", "failure_reason", "updated_at"])
        else:
            dispatch.state = dispatch_state
            dispatch.sent_at = sent_at
            dispatch.failure_reason = failure_reason
            dispatch.save(
                update_fields=["recipient_user", "state", "sent_at", "failure_reason", "updated_at"]
            )
    _publish_internal_todo(dispatch, handled_by=handled_by)
    return dispatch


def _onboarding_subject_metadata(dispatch, candidate=None):
    onboarding = dispatch.anomaly.onboarding
    details = onboarding.details if isinstance(onboarding.details, dict) else {}
    cand_details = candidate.details if candidate and isinstance(candidate.details, dict) else {}
    person_name = str(
        (onboarding.person.name if onboarding.person_id and onboarding.person else "")
        or cand_details.get("name")
        or details.get("person_name")
        or details.get("name")
        or ""
    ).strip()
    employee_no = str(
        (onboarding.person.employee_no if onboarding.person_id and onboarding.person else "")
        or details.get("employee_no")
        or cand_details.get("employee_no")
        or ""
    ).strip()
    department_name = str(
        (
            candidate.training_department.organization_name
            if candidate and candidate.training_department_id and candidate.training_department
            else ""
        )
        or cand_details.get("department")
        or (
            candidate.training_project.project_name
            if candidate and candidate.training_project_id and candidate.training_project
            else ""
        )
        or cand_details.get("project")
        or ""
    ).strip()
    kind_label = OnboardingAnomaly.Kind(dispatch.anomaly.kind).label
    subject = f"{person_name}（{employee_no}）" if person_name and employee_no else person_name
    title = f"{kind_label}：{subject}" if subject else kind_label
    return {
        "title": title,
        "person_name": person_name,
        "employee_no": employee_no,
        "initiator_name": person_name,
        "initiator_department": department_name or employee_no,
    }


def _publish_internal_todo(dispatch, *, handled_by=None):
    from .local_onboarding_account import visible_project_onboarding_case_ids

    references = {"approval_type": TODO_TYPE, "object_id": dispatch.pk}
    task = approval.current_business_task(**references, lock=True)
    permitted = (
        dispatch.state in {"QUEUED", "SENT"}
        and dispatch.recipient_user_id
        and (
            visible_project_onboarding_case_ids(
                dispatch.recipient_user, [dispatch.anomaly.onboarding_id]
            )
        )
    )
    if not permitted:
        if task and task.status == "PENDING":
            approval.finish_business_task(
                **references,
                actor_id=handled_by.pk if handled_by else None,
                status="COMPLETED" if handled_by else "CANCELLED",
                at=timezone.now(),
            )
        if dispatch.state == "QUEUED":
            dispatch.state = "BLOCKED"
            dispatch.failure_reason = "接收人当前没有该入职清单的办理范围"
            dispatch.save(update_fields=["state", "failure_reason", "updated_at"])
        return
    now = timezone.now()
    if not task or task.status != "PENDING":
        candidate = _row_candidate(dispatch.anomaly.onboarding)
        snapshot = _onboarding_subject_metadata(dispatch, candidate)
        task = approval.open_business_task(
            **references,
            object_type="onboarding_anomaly_dispatch",
            initiator_id=None,
            round=task.round + 1 if task else 1,
            snapshot=snapshot,
        )
    reference = str(task.pk)
    if dispatch.state != "SENT" or dispatch.provider_reference != reference:
        dispatch.state = "SENT"
        dispatch.provider_reference = reference
        dispatch.sent_at = now
        dispatch.last_attempt_at = now
        dispatch.attempt_count += 1
        dispatch.save(
            update_fields=[
                "state",
                "provider_reference",
                "sent_at",
                "last_attempt_at",
                "attempt_count",
                "updated_at",
            ]
        )


def onboarding_followup_scope(actor, *, history=False):
    from .onboarding_access import onboarding_enabled

    if not onboarding_enabled() or not permits_onboarding_action(
        actor, "hr.view_pendingonboarding"
    ):
        return OnboardingAnomalyDispatch.objects.none()
    if history:
        visible, _ = _visible_local_onboarding(actor)
        return OnboardingAnomalyDispatch.objects.filter(
            anomaly__onboarding_id__in=visible.values("pk")
        )
    assigned = OnboardingAnomalyDispatch.objects.filter(
        anomaly__recipient_user_id=actor.pk,
        anomaly__state__in=["OPEN", "NEEDS_REVIEW"],
        recipient_user_id=actor.pk,
        recipient_key=F("anomaly__recipient_key"),
        state="SENT",
    )
    case_ids = list(assigned.order_by().values_list("anomaly__onboarding_id", flat=True).distinct())
    if not case_ids:
        return assigned.none()
    visible, _ = _visible_local_onboarding(actor, onboarding_ids=case_ids)
    return assigned.filter(anomaly__onboarding_id__in=visible.values("pk"))


def onboarding_followup_detail(actor, dispatch_id):
    row = onboarding_followup_scope(actor).select_related("anomaly").filter(pk=dispatch_id).first()
    if row is None:
        raise PermissionDenied
    return row.anomaly.onboarding_id


def onboarding_followup_metadata(dispatch_ids) -> dict[int, dict]:
    ids = {int(pk) for pk in dispatch_ids if pk}
    if not ids:
        return {}
    dispatches = list(
        OnboardingAnomalyDispatch.objects.filter(pk__in=ids).select_related(
            "anomaly__onboarding__person"
        )
    )
    cand_ids = set()
    for dispatch in dispatches:
        details = dispatch.anomaly.onboarding.details
        if isinstance(details, dict):
            raw = details.get("local_training_candidate_id")
            try:
                if raw is not None:
                    cand_ids.add(int(raw))
            except (TypeError, ValueError):
                pass
    candidates = (
        Candidate.objects.select_related("training_project", "training_department").in_bulk(
            cand_ids
        )
        if cand_ids
        else {}
    )
    result: dict[int, dict] = {}
    for dispatch in dispatches:
        details = dispatch.anomaly.onboarding.details
        candidate = None
        if isinstance(details, dict):
            try:
                raw = details.get("local_training_candidate_id")
                if raw is not None:
                    candidate = candidates.get(int(raw))
            except (TypeError, ValueError):
                candidate = None
        result[dispatch.pk] = _onboarding_subject_metadata(dispatch, candidate)
    return result


def onboarding_followup_search_ids(actor, term: str) -> list[int]:
    needle = term.strip().casefold()
    if not needle:
        return []
    dispatch_ids = list(onboarding_followup_scope(actor).values_list("pk", flat=True))
    if not dispatch_ids:
        return []
    meta = onboarding_followup_metadata(dispatch_ids)
    matched = []
    for pk, item in meta.items():
        haystack = " ".join(
            str(item.get(key) or "")
            for key in ("title", "person_name", "employee_no", "initiator_department")
        ).casefold()
        if needle in haystack:
            matched.append(pk)
    return matched


def open_contract_failure_anomaly(
    row: PendingOnboarding, *, reason: str, run_date: date | None = None
) -> OnboardingAnomaly:
    """Open an HR follow-up as soon as the provider ends a task without a signature.

    The periodic sweep only runs on reminder dates, so a rejected or expired task
    would otherwise stay silent for days. Reuses the contract-unsigned kind and the
    configured HR owner; repeated calls on the same day stay idempotent.
    """
    key, user, recipient_reason = _hr_target()
    return _write_anomaly(
        row,
        OnboardingAnomaly.Kind.CONTRACT_UNSIGNED,
        (OnboardingAnomaly.RecipientRole.HR, key, user, recipient_reason),
        OnboardingAnomaly.State.NEEDS_REVIEW,
        reason,
        run_date or timezone.localdate(timezone=BJ),
        True,
        "",
    )


@transaction.atomic
def sync_onboarding_intent_reminders(row, candidate):
    """Training pass opens one durable follow-up per current recipient."""
    from .local_onboarding_account import _preparation_facts

    row = PendingOnboarding.objects.select_for_update().get(pk=row.pk)
    resolved = row.status != "ACTIVE" or _preparation_facts(row)["hiring_intent"] in {
        "CONFIRMED",
        "DECLINED",
    }
    recipients = [] if resolved else _recipients(candidate)
    reminders = OnboardingAnomaly.objects.filter(onboarding=row, kind="INTENT_UNCONFIRMED")
    retired = reminders.exclude(state="RESOLVED").exclude(
        recipient_key__in=[recipient[1] for recipient in recipients]
    )
    for reminder in retired:
        reminder.state = "RESOLVED"
        reminder.resolved_at = timezone.now()
        reminder.reason = "" if resolved else "入职意愿跟进人已调整"
        reminder.save(update_fields=["state", "resolved_at", "reason", "evaluated_at"])
        _sync_dispatch(
            reminder,
            recipient_key=reminder.recipient_key,
            recipient_user=reminder.recipient_user,
            state="RESOLVED",
        )
    today = timezone.localdate(timezone=BJ)
    for recipient in recipients:
        existing = reminders.filter(recipient_key=recipient[1]).order_by("pk").first()
        _write_anomaly(
            row,
            "INTENT_UNCONFIRMED",
            recipient,
            "OPEN",
            "请跟进入职意愿并由人事确认",
            existing.reminder_date if existing else today,
            False,
            "training_passed",
        )


def refresh_onboarding_anomalies(actor, *, run_date: date | None = None) -> list[OnboardingAnomaly]:
    """按指定北京时间提醒日生成或更新异常待办，重复调用保持幂等。"""
    authorize_onboarding_action(actor, "hr.view_pendingonboarding")
    run_date = run_date or timezone.localdate(timezone=BJ)
    if run_date not in reminder_dates(run_date.year, run_date.month):
        return []
    regular_day = run_date in _regular_reminder_dates(run_date.year, run_date.month)
    rows, _ = _visible_local_onboarding(actor)
    result_rows = {
        item["id"]: item
        for item in __import__(
            "modules.hr.use_cases.local_onboarding_account",
            fromlist=["list_local_onboarding_accounts"],
        ).list_local_onboarding_accounts(actor)
    }
    created = []
    for onboarding in rows:
        row = result_rows.get(onboarding.pk)
        candidate = _row_candidate(onboarding)
        if row is None or candidate is None:
            continue
        handoff = (
            "project_ended"
            if candidate.training_project
            and candidate.training_project.status in TERMINAL_PROJECT_STATUSES
            else ""
        )
        for kind in OnboardingAnomaly.Kind.values:
            if kind == OnboardingAnomaly.Kind.INTENT_UNCONFIRMED:
                sync_onboarding_intent_reminders(onboarding, candidate)
                continue
            if not regular_day and kind == OnboardingAnomaly.Kind.ACCOUNT_UNACTIVATED:
                continue
            state, reason = _evaluate_fact(kind, row, onboarding, candidate)
            for recipient in _recipients(candidate):
                if not regular_day and recipient[0] != OnboardingAnomaly.RecipientRole.HR:
                    continue
                created.append(
                    _write_anomaly(
                        onboarding,
                        kind,
                        recipient,
                        state,
                        reason,
                        run_date,
                        _priority(run_date, kind),
                        handoff,
                    )
                )
    return created


def list_onboarding_anomalies(actor, onboarding_id: int) -> list[dict]:
    authorize_onboarding_action(actor, "hr.view_pendingonboarding")
    visible, _ = _visible_local_onboarding(actor)
    if not visible.filter(pk=onboarding_id).exists():
        return []
    rows = (
        OnboardingAnomaly.objects.filter(onboarding_id=onboarding_id)
        .select_related("recipient_user")
        .prefetch_related("dispatches")
        .order_by("-reminder_date", "kind", "recipient_key")
    )
    return [_view(item) for item in rows]


def _lock_visible_anomaly(actor, anomaly_id: int):
    """Lock one anomaly only after applying the existing onboarding scope."""
    authorize_onboarding_action(actor, "hr.change_pendingonboarding")
    from modules.iam import services as iam

    visible, _ = _visible_local_onboarding(actor, write=True)
    anomaly = (
        OnboardingAnomaly.objects.select_for_update(of=("self",))
        .select_related("onboarding", "recipient_user")
        .filter(pk=anomaly_id, onboarding_id__in=visible.values("pk"))
        .first()
    )
    if anomaly is None:
        raise HttpError(404, "异常提醒不存在或不在当前办理范围")
    if anomaly.recipient_user_id != actor.pk and iam.business_permissions_enabled():
        try:
            can_process_all = (
                iam.business_permission_scope(actor, "hr.manage_onboarding_cases") == "all"
            )
        except PermissionDenied:
            can_process_all = False
        if not can_process_all:
            raise PermissionDenied
    return anomaly


def _unredacted_material_check(onboarding, candidate) -> dict:
    from ..models import OnboardingMaterialIntake
    from .local_onboarding_account import _linked_material_check

    submissions = list(
        OnboardingMaterialIntake.objects.filter(
            submitted_at__isnull=False,
            receipt__onboarding_id=onboarding.pk,
        ).select_related("receipt")
    )
    # 仅在服务端核对入职资料完整性状态，绝不向调用方暴露个人资料正文。
    onboarding.training_candidate = str(candidate.pk)
    material_check, _ = _linked_material_check(onboarding, submissions, can_review=True)
    return material_check


def _evaluate_fact(kind, row, onboarding, candidate):
    evaluated_row = row
    if (
        kind == OnboardingAnomaly.Kind.MATERIAL_INCOMPLETE
        and (row.get("material_check") or {}).get("state") == "SUBMITTED"
    ):
        evaluated_row = {
            **row,
            "material_check": _unredacted_material_check(onboarding, candidate),
        }
    return _fact(kind, evaluated_row)


@transaction.atomic
def recheck_onboarding_anomaly(actor, anomaly_id: int, *, require_resolved: bool = False) -> dict:
    """Re-read local onboarding facts before changing an anomaly state.

    A resolve request can only succeed when the current account, contract, or
    material fact is actually resolved.  The endpoint never clears an item by
    merely accepting a button click.
    """
    anomaly = _lock_visible_anomaly(actor, anomaly_id)
    from .local_onboarding_account import list_local_onboarding_accounts

    row = next(
        (
            item
            for item in list_local_onboarding_accounts(actor)
            if item.get("id") == anomaly.onboarding_id
        ),
        None,
    )
    candidate = _row_candidate(anomaly.onboarding)
    if row is None or candidate is None:
        state, reason = OnboardingAnomaly.State.NEEDS_REVIEW, "入职清单事实读取失败，待核对"
    else:
        state, reason = _evaluate_fact(anomaly.kind, row, anomaly.onboarding, candidate)

    recipient_user, _ = _target_user(anomaly.recipient_user)
    if require_resolved and state != OnboardingAnomaly.State.RESOLVED:
        raise HttpError(409, "当前事实尚未满足解决条件，请先完成核对")

    anomaly.state = state
    anomaly.reason = reason
    # 保留原归属接收人以便留痕与后续核对；仅在同步待办时过滤停用/失权账号。
    anomaly.resolved_at = timezone.now() if state == OnboardingAnomaly.State.RESOLVED else None
    anomaly.save(update_fields=["state", "reason", "resolved_at", "evaluated_at"])
    _sync_dispatch(
        anomaly,
        recipient_key=anomaly.recipient_key,
        recipient_user=recipient_user,
        state=state,
        handled_by=actor if state == OnboardingAnomaly.State.RESOLVED else None,
    )
    action = "onboarding.anomaly_resolved" if require_resolved else "onboarding.anomaly_rechecked"
    record_business_operation(
        actor=actor,
        action=action,
        object_type="onboarding_anomaly",
        object_id=anomaly.pk,
        after={
            "state": anomaly.state,
            "kind": anomaly.kind,
            "recipient_key": anomaly.recipient_key,
            "created": False,
        },
        reason="重新核对入职异常事实" if not require_resolved else "确认入职异常已解决",
    )
    return _view(anomaly)


def _recipient_display_names(user_ids) -> dict[int, str]:
    ids = {user_id for user_id in user_ids if user_id}
    if not ids:
        return {}
    from modules.iam.models import UserPersonLink

    names: dict[int, str] = {}
    for user_id, person_name in (
        UserPersonLink.objects.filter(user_id__in=ids)
        .values_list("user_id", "person__name")
        .iterator()
    ):
        if user_id not in names and person_name and person_name.strip():
            names[user_id] = person_name.strip()
    return names


def _recipient_display_name(user, *, person_names: dict[int, str] | None = None) -> str | None:
    if not user:
        return None
    if person_names is None:
        person_names = _recipient_display_names([user.pk])
    person_name = person_names.get(user.pk)
    if person_name:
        return person_name
    full_name = user.get_full_name().strip()
    return full_name or user.get_username()


def _view(
    item: OnboardingAnomaly,
    *,
    person_names: dict[int, str] | None = None,
    dispatches=None,
) -> dict:
    if dispatches is None:
        dispatches = item.dispatches.order_by("-updated_at", "-pk")
    return {
        "id": item.pk,
        "kind": item.kind,
        "state": item.state,
        "recipient_role": item.recipient_role,
        "recipient_user_id": item.recipient_user_id,
        "recipient_name": _recipient_display_name(item.recipient_user, person_names=person_names),
        "reminder_date": item.reminder_date,
        "priority": item.priority,
        "reason": item.reason or None,
        "handoff_basis": item.handoff_basis or None,
        "resolved_at": item.resolved_at,
        "dispatches": [
            {
                "id": dispatch.pk,
                "channel": dispatch.channel,
                "recipient_key": dispatch.recipient_key,
                "recipient_user_id": dispatch.recipient_user_id,
                "state": dispatch.state,
                "attempt_count": dispatch.attempt_count,
                "queued_at": dispatch.queued_at,
                "last_attempt_at": dispatch.last_attempt_at,
                "sent_at": dispatch.sent_at,
                "provider_reference": dispatch.provider_reference or None,
                "failure_reason": dispatch.failure_reason or None,
            }
            for dispatch in dispatches
        ],
    }
