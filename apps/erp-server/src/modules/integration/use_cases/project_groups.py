"""Durable delivery, fenced single POST and read-only reconciliation."""

import logging
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation import services as annotation
from modules.audit.services import record_business_operation

from ..feishu.project_group_client import FeishuProjectGroupClient, GroupClientError
from ..models import ProjectGroupRequest
from .project_group_configuration import (
    fingerprint,
    frozen_pm_member,
    validate_frozen_audience,
)

logger = logging.getLogger(__name__)
group_client = FeishuProjectGroupClient
REASONS = {
    "snapshot_missing": "申请缺少提交时的完整建群快照",
    "snapshot_capture_failed": "提交时未能取得完整建群快照",
    "configuration_missing": "提交时未启用建群配置",
    "configuration_ambiguous": "提交时存在多个匹配的建群配置",
    "configuration_invalid": "建群配置或可信租户已失效",
    "configuration_disabled": "建群配置已停用",
    "execution_disabled": "服务器尚未启用飞书建群执行",
    "identity_invalid": "成员的可信飞书身份缺失或已变更",
    "person_invalid": "成员的在职状态或公司归属无效",
    "department_ambiguous": "PMO部门任职存在不完整或冲突记录",
    "name_incomplete": "群名所需的客户、项目名称或编号不完整",
    "member_limit": "完整成员超过单次建群上限或成员集合无效",
    "upstream_rejected": "飞书拒绝了建群请求，请检查应用权限及成员范围",
    "upstream_unavailable": "飞书请求结果无法确认，系统不会重复创建",
    "upstream_invalid": "飞书响应无法确认，系统不会重复创建",
    "verification_mismatch": "已观察到群，但名称、群主、租户、完整成员或机器人身份核验不一致",
    "verification_incomplete": "已观察到群，尚未完成核验",
    "attempt_interrupted": "建群执行中断，结果待核实，系统不会重复创建",
    "delivery_exhausted": "任务投递已达到重试上限，尚未发起建群",
    "internal_error": "建群执行未能完成，结果待核实",
    "invalid_request": "建群参数校验失败",
    "member_status_unavailable": "无法读取完整的飞书成员状态，请检查通讯录权限与可见范围",
    "member_status_retry_pending": "飞书成员状态暂时不可用，等待自动重试，尚未发起建群",
    "member_status_retry_exhausted": "飞书成员状态读取已达到重试上限，尚未发起建群，请人工核实",
    "no_active_members": "所有拟入群成员均已离职或冻结，未创建群",
    "pm_inactive": "项目责任 PM 的飞书账号已离职或冻结，无法设为群主，未创建群",
}


def enqueue_project_group(request_id):
    from ..tasks import execute_project_group_task

    now = timezone.now()
    with transaction.atomic():
        row = ProjectGroupRequest.objects.select_for_update().get(pk=request_id)
        if row.state != "PENDING" or row.attempt_started_at or row.delivery_attempts >= 3:
            return
        # An earlier successful publication can still be waiting on the worker.
        # A member-read retry starts a new round after that delivery was consumed.
        retrying = row.reason_code == "member_status_retry_pending"
        queued = row.delivery_at is not None and not retrying and not row.delivery_error
        if (
            (retrying or queued)
            and row.delivery_at
            and row.delivery_at > now - timedelta(minutes=5)
        ):
            return
        row.delivery_attempts += 1
        row.delivery_at = now
        row.delivery_error = False
        row.reason_code = ""
        row.save(
            update_fields=[
                "delivery_attempts",
                "delivery_at",
                "delivery_error",
                "reason_code",
                "updated_at",
            ]
        )
    try:
        execute_project_group_task.delay(str(request_id))
    except Exception:
        if not queued:
            ProjectGroupRequest.objects.filter(
                pk=request_id,
                state="PENDING",
                delivery_attempts=row.delivery_attempts,
                reason_code="",
            ).update(delivery_error=True)
        logger.warning("Project group queue delivery failed request=%s", request_id)


@transaction.atomic
def schedule_project_group_creation(application_kind, application_id, approval_round, snapshot):
    proof = annotation.project_group_approval_proof(
        application_kind, application_id, approval_round
    )
    if fingerprint(snapshot) != fingerprint(proof):
        raise HttpError(409, "建群事件快照不匹配")
    digest = fingerprint(proof)
    audience = proof["audience"]
    parts = [
        audience.get("customer_name"),
        audience.get("main_project_name") or audience.get("project_name"),
        proof.get("project_code"),
    ]
    valid_name = all(isinstance(value, str) and value.strip() for value in parts)
    reason = audience.get("error") or ("" if valid_name else "name_incomplete")
    row, created = ProjectGroupRequest.objects.get_or_create(
        application_kind=application_kind,
        application_id=application_id,
        approval_round=approval_round,
        defaults={
            "event_id": proof["event_id"],
            "project_id": proof["project_id"],
            "snapshot": proof,
            "fingerprint": digest,
            "group_name": " · ".join(parts) if valid_name else "",
            "state": "FAILED" if reason else "PENDING",
            "reason_code": reason,
        },
    )
    if row.fingerprint != digest:
        raise HttpError(409, "同一审核事件的建群快照冲突")
    if created and row.state == "PENDING":

        def deliver():
            try:
                enqueue_project_group(row.pk)
            except Exception:
                logger.warning("Project group delivery deferred request=%s", row.pk)

        transaction.on_commit(deliver, robust=True)
    return row


def project_group_result(actor, project_id):
    annotation.authorize_project_group_read(actor, project_id)
    row = ProjectGroupRequest.objects.filter(project_id=project_id).first()
    if not row:
        undelivered = annotation.project_group_undelivered_result(project_id)
        if undelivered:
            return undelivered
        return {
            "request_id": None,
            "state": None,
            "group_name": "",
            "chat_id": "",
            "reason": "未触发自动建群",
            "member_count": 0,
            "verified_member_count": 0,
            "owner_name": "",
        }
    owner_name = ""
    if row.state == "SUCCEEDED" and row.owner_person_id is not None:
        owner = next(
            (
                member
                for member in row.snapshot.get("audience", {}).get("members", [])
                if member.get("person_id") == row.owner_person_id
            ),
            None,
        )
        if isinstance(owner, dict) and isinstance(owner.get("name"), str):
            owner_name = owner["name"]
    return {
        "request_id": str(row.pk),
        "state": row.state,
        "group_name": row.group_name,
        "chat_id": row.chat_id,
        "reason": REASONS.get(row.reason_code, "建群尚未完成" if row.reason_code else ""),
        "member_count": len(row.snapshot.get("audience", {}).get("members", []))
        - len(row.excluded_members),
        "excluded_member_count": len(row.excluded_members),
        "verified_member_count": len(row.verified_members),
        "owner_name": owner_name,
    }


def project_group_summaries(project_ids):
    """Read projection; callers must supply only projects already authorized for reading."""
    return {
        row["project_id"]: {
            "project_group_state": row["state"],
            "project_group_chat_id": row["chat_id"] if row["state"] == "SUCCEEDED" else "",
        }
        for row in ProjectGroupRequest.objects.filter(project_id__in=project_ids).values(
            "project_id", "state", "chat_id"
        )
    }


def resume_disabled_project_group_creation(request_id):
    return resume_project_group_creation(request_id)


@transaction.atomic
def resume_project_group_creation(request_id, *, allow_confirmed_rejection=False):
    """Privileged maintenance: resume pre-create failure or an explicitly confirmed rejection.

    Not exposed through an API or Assistant tool. Never recover an uncertain create.
    """
    row = ProjectGroupRequest.objects.select_for_update().get(pk=request_id)
    if row.state in {"PENDING", "SUCCEEDED"}:
        return row.state
    rejected = allow_confirmed_rejection and row.reason_code == "upstream_rejected"
    if (
        row.state != "FAILED"
        or not (row.reason_code in {"execution_disabled", "member_status_unavailable"} or rejected)
        or row.chat_id
        or (row.attempt_started_at and not rejected)
        or row.delivery_attempts >= 3
    ):
        raise HttpError(409, "该建群任务不能安全补执行，请人工核实")
    try:
        validate_frozen_audience(row.snapshot["audience"])
        proof = annotation.project_group_approval_proof(
            row.application_kind, row.application_id, row.approval_round
        )
        if fingerprint(proof) != row.fingerprint:
            raise ValueError("snapshot_missing")
    except (ValueError, KeyError):
        raise HttpError(409, "建群配置或原始成员快照已失效，请人工核实") from None
    before = {
        "state": row.state,
        "reason_code": row.reason_code,
        "attempt_started_at": row.attempt_started_at,
    }
    row.state, row.reason_code, row.delivery_error, row.delivery_at = "PENDING", "", False, None
    row.attempt_started_at = None
    row.owner_person_id = None
    row.save(
        update_fields=[
            "state",
            "reason_code",
            "delivery_error",
            "delivery_at",
            "attempt_started_at",
            "owner_person_id",
            "updated_at",
        ]
    )
    record_business_operation(
        actor=None,
        action="project_group.execution_resumed",
        object_type="project_group_execution",
        object_id=row.project_id,
        before=before,
        after={"state": "PENDING", "reason_code": "", "request_id": str(row.pk)},
        reason="经服务器运维授权，恢复执行前被拦截或已明确拒绝且没有群ID的原任务",
    )
    transaction.on_commit(lambda: enqueue_project_group(row.pk), robust=True)
    return row.state


def execute_project_group_creation(request_id):
    now, fence = timezone.now(), uuid4()
    with transaction.atomic():
        row = ProjectGroupRequest.objects.select_for_update().get(pk=request_id)
        if row.state in {"SUCCEEDED", "FAILED"} or row.lease_until and row.lease_until > now:
            return row.state
        # Only the durable dispatcher releases a queued member-read retry. A
        # duplicate worker delivery must not bypass its delay or consume no budget.
        if row.state == "PENDING" and row.reason_code == "member_status_retry_pending":
            return row.state
        if row.attempt_started_at and not row.chat_id:
            row.state, row.reason_code, row.lease_until = "UNKNOWN", "attempt_interrupted", None
            row.save(update_fields=["state", "reason_code", "lease_until", "updated_at"])
            return row.state
        if row.state == "UNKNOWN" and not row.chat_id:
            return row.state
        try:
            validate_frozen_audience(row.snapshot["audience"])
        except (ValueError, KeyError) as error:
            row.state = "UNKNOWN" if row.chat_id else "FAILED"
            row.reason_code = str(error) if str(error) in REASONS else "snapshot_missing"
            row.save(update_fields=["state", "reason_code", "updated_at"])
            return row.state
        creating = row.attempt_started_at is None
        if creating and (
            row.delivery_attempts == 0 or row.delivery_at is None or row.state == "RUNNING"
        ):
            # Direct/resumed execution and an expired pre-create lease need a
            # new slot when the dispatcher has not already counted this attempt.
            if row.delivery_attempts >= 3:
                row.state, row.reason_code, row.lease_until = (
                    "FAILED",
                    "member_status_retry_exhausted",
                    None,
                )
                row.save(update_fields=["state", "reason_code", "lease_until", "updated_at"])
                return row.state
            row.delivery_attempts += 1
            row.delivery_at = now
        row.state, row.fence, row.lease_until = "RUNNING", fence, now + timedelta(minutes=5)
        row.save(
            update_fields=[
                "state",
                "fence",
                "lease_until",
                "attempt_started_at",
                "delivery_attempts",
                "delivery_at",
                "updated_at",
            ]
        )
    client = group_client()
    audience = row.snapshot["audience"]
    pm_member = frozen_pm_member(audience)
    excluded_ids = {m["person_id"] for m in row.excluded_members}
    ids = [
        member["open_id"]
        for member in audience["members"]
        if member["person_id"] not in excluded_ids
    ]
    try:
        if creating:
            all_ids = [member["open_id"] for member in audience["members"]]
            statuses = client.member_statuses(all_ids)
            exclusions = [
                {"person_id": m["person_id"], **statuses[m["open_id"]]}
                for m in audience["members"]
                if any(statuses[m["open_id"]].values())
            ]
            excluded_ids = {m["person_id"] for m in exclusions}
            ids = [m["open_id"] for m in audience["members"] if m["person_id"] not in excluded_ids]
            if not ids:
                raise GroupClientError("no_active_members")
            if pm_member["person_id"] in excluded_ids:
                raise GroupClientError("pm_inactive")
            with transaction.atomic():
                current = ProjectGroupRequest.objects.select_for_update().get(pk=row.pk)
                if (
                    current.fence != fence
                    or current.state != "RUNNING"
                    or not current.lease_until
                    or current.lease_until <= timezone.now()
                ):
                    return current.state
                current.excluded_members = exclusions
                current.owner_person_id = pm_member["person_id"]
                current.attempt_started_at = timezone.now()
                current.save(
                    update_fields=[
                        "excluded_members",
                        "owner_person_id",
                        "attempt_started_at",
                        "updated_at",
                    ]
                )
                row.excluded_members = exclusions
                row.owner_person_id = pm_member["person_id"]
                if exclusions:
                    record_business_operation(
                        actor=None,
                        action="project_group.members_filtered",
                        object_type="project_group_execution",
                        object_id=row.project_id,
                        after={
                            "request_id": str(row.pk),
                            "excluded_person_ids": sorted(excluded_ids),
                            "excluded_member_count": len(exclusions),
                        },
                        reason="按已确认规则排除飞书已离职或冻结成员，保留原审批快照",
                    )
            chat_id = client.create(
                request_id=str(row.pk),
                name=row.group_name,
                open_ids=ids,
                owner_open_id=pm_member["open_id"],
            )
            # Persist observed identity before any verification I/O. A late worker
            # may retain the observation, but cannot declare success after expiry.
            ProjectGroupRequest.objects.filter(pk=row.pk, fence=fence).exclude(
                state="SUCCEEDED"
            ).update(chat_id=chat_id)
            row.chat_id = chat_id
        expected_owner_open_id = None
        if row.owner_person_id is not None:
            owner_member = next(
                (
                    member
                    for member in audience["members"]
                    if member["person_id"] == row.owner_person_id
                ),
                None,
            )
            if not owner_member or owner_member["person_id"] in excluded_ids:
                raise GroupClientError("verification_mismatch", uncertain=True)
            expected_owner_open_id = owner_member["open_id"]
        verified = client.verify(
            chat_id=row.chat_id,
            name=row.group_name,
            open_ids=ids,
            tenant_key=audience["tenant_key"],
            owner_open_id=expected_owner_open_id,
        )
        state, reason = "SUCCEEDED", ""
    except GroupClientError as error:
        state = "UNKNOWN" if row.chat_id or error.uncertain else "FAILED"
        reason, verified = error.code, []
        if (
            creating
            and not row.chat_id
            and not error.uncertain
            and error.code == "member_status_unavailable"
            and error.retryable
        ):
            state, reason = (
                ("PENDING", "member_status_retry_pending")
                if row.delivery_attempts < 3
                else ("FAILED", "member_status_retry_exhausted")
            )
    except Exception:
        state, reason, verified = "UNKNOWN", "internal_error", []
        logger.warning("Project group execution interrupted request=%s", request_id)
    updated = ProjectGroupRequest.objects.filter(
        pk=row.pk, fence=fence, state="RUNNING", lease_until__gt=timezone.now()
    ).update(
        state=state,
        reason_code=reason,
        verified_members=verified,
        lease_until=None,
        updated_at=timezone.now(),
    )
    if not updated:
        return ProjectGroupRequest.objects.get(pk=row.pk).state
    return state


def recover_project_group_deliveries(*, limit=100):
    count = 0
    for kind, application_id, approval_round in annotation.project_group_approval_candidates(
        limit=limit
    ):
        try:
            annotation.publish_project_group_approval(kind, application_id, approval_round)
            count += 1
        except Exception:
            logger.warning("Project group event delivery failed application=%s", application_id)
    stale = timezone.now() - timedelta(minutes=5)
    for row in (
        ProjectGroupRequest.objects.filter(state="PENDING", attempt_started_at__isnull=True)
        .filter(Q(delivery_at__isnull=True) | Q(delivery_at__lt=stale))
        .filter(Q(delivery_attempts__lt=3) | Q(delivery_error=True))
        .order_by("created_at")[:limit]
    ):
        if row.delivery_attempts >= 3:
            ProjectGroupRequest.objects.filter(
                pk=row.pk,
                state="PENDING",
                attempt_started_at__isnull=True,
                delivery_error=True,
                delivery_attempts=row.delivery_attempts,
                delivery_at=row.delivery_at,
            ).update(state="FAILED", reason_code="delivery_exhausted")
        else:
            enqueue_project_group(row.pk)
    return count


def reconcile_project_group_results(*, limit=100):
    now = timezone.now()
    rows = ProjectGroupRequest.objects.filter(
        Q(state="RUNNING", lease_until__lte=now) | (Q(state="UNKNOWN") & ~Q(chat_id=""))
    ).order_by("updated_at")[:limit]
    for row in rows:
        execute_project_group_creation(row.pk)
    return len(rows)
