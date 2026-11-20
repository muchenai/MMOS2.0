"""Only the authorized applicant requests a real test. Workers recheck scope before sending."""

import logging
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.iam.models import FeishuIdentity

from ..feishu.approval_client import ApprovalReadError
from ..feishu.apps import login_app
from ..feishu.outing import OUTING_CODE, draft_outing_form
from ..feishu.outing_pilot import (
    DEFINITION_REQUIRED,
    TERMINAL_STATES,
    FeishuOutingPilotClient,
    pilot_profile,
)
from ..models import FeishuOutingTestRequest, FeishuPersonMapping, FeishuSyncConfig
from .approval_display_access import outing_configs
from .approval_inbox import scoped_digest
from .outing_approval import _scope
from .outing_submission import official_outing_context, official_outing_route

logger = logging.getLogger(__name__)
MAX_READ_FAILURES = 5
MAX_SEND_ATTEMPTS = 2
PREVIEW_SALT = "integration.official-outing-preview.v1"


def _context(actor, *, official=False):
    if official:
        return official_outing_context(actor)

    from modules.iam.services import active_person_id

    people, _ = _scope(actor)
    profile = pilot_profile()
    if profile is None:
        return None
    if (
        active_person_id(actor) != profile.applicant_id
        or not people.filter(pk=profile.applicant_id).exists()
    ):
        raise PermissionDenied
    config = outing_configs().select_related("tenant").first()
    if config is None:
        return None
    mappings = {
        value.person_id: value
        for value in FeishuPersonMapping.objects.filter(
            app_id=config.app_id,
            tenant=config.tenant,
            person_id__in={profile.applicant_id, profile.approver_id},
            person__company_id=config.company_id,
            person__person_type="INTERNAL",
            person__status="ACTIVE",
            open_id__regex=r"^ou_[a-zA-Z0-9_-]{1,125}$",
        )
        .exclude(person__employment_status="LEFT")
        .select_related("person")
        if value.employee_no_snapshot == value.person.employee_no
    }
    applicant, approver = mappings.get(profile.applicant_id), mappings.get(profile.approver_id)
    if (
        not applicant
        or not approver
        or not FeishuIdentity.objects.filter(
            user=actor,
            is_active=True,
            app_id=login_app().app_id,
            tenant_key=config.tenant.tenant_key,
            employee_no=applicant.employee_no_snapshot,
            open_id__regex=r"^ou_[a-zA-Z0-9_-]{1,125}$",
        ).exists()
    ):
        return None
    digest = scoped_digest(
        config.pk,
        config.version,
        profile.code,
        profile.definition_sha256,
        profile.node_id,
        applicant.pk,
        applicant.version,
        applicant.open_id,
        approver.pk,
        approver.version,
        approver.open_id,
    )
    return profile, config, applicant, approver, digest


def _eligible(row):
    try:
        context = _context(row.actor, official=row.definition_code == OUTING_CODE)
    except PermissionDenied:
        return None
    if (
        not context
        or context[1].pk != row.config_id
        or context[1].version != row.config_version
        or context[0].code != row.definition_code
        or context[-1] != row.context_hash
    ):
        return None
    return context


def _queue(request_id):
    from ..tasks import advance_outing_test_task

    try:
        advance_outing_test_task.delay(request_id)
    except Exception:
        # The bounded database scanner will pick up the still-due receipt.
        logger.warning("outing_test_queue_unavailable")


def _view(row):
    return dict(
        id=row.pk,
        state=row.state,
        instance_code=row.upstream_instance_code or None,
        serial_number=row.upstream_serial_number or None,
        feishu_status=row.upstream_status or None,
        approver_seen=row.approver_seen,
        updated_at=row.updated_at,
        can_refresh=row.state not in {"BLOCKED", "FAILED"},
        last_error_code=row.last_error_code,
    )


def outing_test_requests(actor, *, official=False):
    try:
        context = _context(actor, official=official)
    except PermissionDenied:
        # Avoid telling unrelated readers which test participants were selected.
        return {"enabled": False, "items": []}
    if context is None:
        return {"enabled": False, "items": []}
    rows = FeishuOutingTestRequest.objects.filter(
        actor=actor,
        config=context[1],
        context_hash=context[-1],
        definition_code=context[0].code,
    ).order_by("-pk")[:20]
    return {
        "enabled": not official or settings.FEISHU_OUTING_SUBMIT_ENABLED,
        "items": [_view(row) for row in rows],
    }


@sensitive_variables()
def _test_draft(data, *, official=False):
    try:
        _, fields = draft_outing_form(data)
    except (ValueError, OverflowError):
        raise HttpError(422, "请核对外出时间和事由。") from None
    reason = fields["reason"]
    if not official and not reason.startswith("【测试】"):
        reason = "【测试】" + reason
    if len(reason) > 4000:
        raise HttpError(422, "外出事由（含测试标记）不能超过 4000 字。")
    return {**fields, "reason": reason}


def _submission_context(actor, *, official):
    if official and not settings.FEISHU_OUTING_SUBMIT_ENABLED:
        raise HttpError(409, "正式外出申请提交尚未启用。")
    context = _context(actor, official=official)
    if context is None:
        raise HttpError(409, "请核对人事应用配置及当前员工身份绑定。")
    return context


def _preview_binding(context, fields, choices):
    return scoped_digest(context[-1], fields, choices)


@sensitive_variables()
def preview_outing_test(actor, data, *, official=False, client=None):
    context = _submission_context(actor, official=official)
    fields = _test_draft(data, official=official)
    fields.pop("outing_type")
    response = dict(applicant=context[2].person.name, **fields)
    if not official:
        return response
    choices = data["approver_numbers"]
    adapter = client or FeishuOutingPilotClient(app_id=context[1].app_id)
    try:
        _, _, selections, digest = official_outing_route(adapter, context, data, choices)
    except ApprovalReadError:
        raise HttpError(503, "飞书未能确认当前申请的审批流程，暂不能提交。") from None
    token = None
    if all(node["selected_name"] is not None for node in selections):
        token = signing.dumps(
            {
                "binding": _preview_binding(context, _test_draft(data, official=True), choices),
                "routing": digest,
            },
            salt=PREVIEW_SALT,
        )
    return {**response, "nodes": selections, "preview_token": token}


@sensitive_variables()
def start_outing_test(actor, data, *, official=False):
    context = _submission_context(actor, official=official)
    fields = _test_draft(data, official=official)
    if official:
        choices = data["approver_numbers"]
        binding = _preview_binding(context, fields, choices)
        try:
            proof = signing.loads(data["preview_token"], salt=PREVIEW_SALT, max_age=900)
            if proof.get("binding") != binding or not proof.get("routing"):
                raise signing.BadSignature
        except signing.BadSignature:
            raise HttpError(409, "表单或审批人已变化，或预览已过期，请重新核对。") from None
        fields.update(approver_numbers=choices, routing=proof["routing"])
    profile, config, *_ = context
    request_uuid = uuid5(
        NAMESPACE_URL,
        f"urn:mmos:{'outing' if official else 'outing-test'}:"
        f"{config.app_id}:{config.tenant_id}:{actor.pk}:{data['request_id']}",
    )
    with transaction.atomic():
        FeishuSyncConfig.objects.select_for_update().get(pk=config.pk)
        fresh = _submission_context(actor, official=official)
        if fresh is None or fresh[-1] != context[-1]:
            raise HttpError(409, "审批配置或人员绑定已变化，请重新核对。")
        row, created = FeishuOutingTestRequest.objects.get_or_create(
            request_uuid=request_uuid,
            defaults=dict(
                actor=actor,
                config=config,
                config_version=config.version,
                definition_code=profile.code,
                context_hash=fresh[-1],
                draft=fields,
                due_at=timezone.now(),
            ),
        )
        if not created and (
            row.actor_id != actor.pk or row.context_hash != fresh[-1] or row.draft != fields
        ):
            raise HttpError(409, "本次提交编号已用于另一份申请或旧配置。")
        if created:
            transaction.on_commit(lambda: _queue(row.pk), robust=True)
        return _view(row)


def refresh_outing_test(actor, request_id, *, official=False):
    context = _context(actor, official=official)
    if context is None:
        raise Http404
    with transaction.atomic():
        row = (
            FeishuOutingTestRequest.objects.select_for_update()
            .filter(
                pk=request_id,
                actor=actor,
                context_hash=context[-1],
                definition_code=context[0].code,
            )
            .first()
        )
        if not row:
            raise Http404
        if row.state in {"BLOCKED", "FAILED"}:
            raise HttpError(409, "此申请已停止发出，请核对原请求结果。")
        if not row.lease_until or row.lease_until <= timezone.now():
            row.read_failures = 0
            row.due_at = timezone.now()
            row.save(update_fields=["read_failures", "due_at", "updated_at"])
            transaction.on_commit(lambda: _queue(row.pk), robust=True)
        return _view(row)


def record_outing_test_event(event):
    """An SDK observation is only a trigger. It never supplies the displayed status."""
    profile = pilot_profile()
    if (
        event.approval_code != OUTING_CODE
        and (profile is None or event.approval_code != profile.code)
        or event.transport != "SDK_WEBSOCKET"
        or event.provider != "FEISHU_APPROVAL_V1"
        or not event.verified_at
        or not event.event_version
        or event.app_id != event.config.app_id
        or event.tenant_id != event.config.tenant_id
    ):
        return
    rows = FeishuOutingTestRequest.objects.filter(
        config__in=outing_configs(),
        config_id=event.config_id,
        config_version=event.config_version,
        definition_code=event.approval_code,
        upstream_instance_code=event.instance_code,
        latest_event_version__lt=event.event_version,
    ).exclude(state__in=["BLOCKED", "FAILED"])
    for pk in rows.values_list("pk", flat=True):
        if rows.filter(pk=pk).update(
            latest_event_version=event.event_version, due_at=timezone.now()
        ):
            _queue(pk)


def queue_due_outing_tests():
    now = timezone.now()
    ids = list(
        FeishuOutingTestRequest.objects.filter(due_at__lte=now)
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
        .order_by("due_at")
        .values_list("pk", flat=True)[:20]
    )
    for pk in ids:
        transaction.on_commit(lambda pk=pk: _queue(pk), robust=True)
    return len(ids)


def _finish(row_id, lease, *, event_version, instance=None, accepted_code="", failure="", stop=""):
    with transaction.atomic():
        row = FeishuOutingTestRequest.objects.select_for_update().get(pk=row_id)
        if row.lease_until != lease:
            return
        row.lease_until = None
        shifted = row.latest_event_version > event_version
        if accepted_code or instance:
            code = instance.code if instance else accepted_code
            if row.upstream_instance_code and row.upstream_instance_code != code:
                row.state, row.last_error_code, row.due_at = (
                    "BLOCKED",
                    "outing_test_instance_mismatch",
                    None,
                )
                row.save()
                return
            row.state, row.upstream_instance_code = "ACCEPTED", code
            if instance:
                row.upstream_serial_number = instance.serial
                # A stale PENDING snapshot cannot erase a verified terminal result.
                if not (row.upstream_status in TERMINAL_STATES and instance.status == "PENDING"):
                    row.upstream_status = instance.status
                row.approver_seen |= instance.approver_seen
            row.read_failures, row.last_error_code = 0, ""
            row.due_at = (
                None
                if row.upstream_status in TERMINAL_STATES
                else timezone.now() + timedelta(minutes=1)
            )
        else:
            row.read_failures += 1
            row.last_error_code = failure
            if stop:
                row.state = stop
            elif not row.upstream_instance_code:
                row.state = "UNKNOWN"
            if stop or row.read_failures >= MAX_READ_FAILURES:
                row.due_at = None
            else:
                row.due_at = timezone.now() + timedelta(minutes=1)
        if shifted and not stop:
            row.due_at = timezone.now()
        row.save()


@sensitive_variables()
def advance_outing_test(row_id, *, client=None):
    now = timezone.now()
    with transaction.atomic():
        row = (
            FeishuOutingTestRequest.objects.select_for_update()
            .filter(
                pk=row_id,
                due_at__lte=now,
            )
            .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=now))
            .first()
        )
        if row is None:
            return
        lease = now + timedelta(minutes=2)
        row.lease_until = lease
        row.save(update_fields=["lease_until"])
    event_version = row.latest_event_version

    def finish(**outcome):
        return _finish(row_id, lease, event_version=event_version, **outcome)

    context = _eligible(row)
    if context is None:
        return finish(failure="outing_test_authority_changed", stop="BLOCKED")
    profile, config, applicant, approver, _ = context
    official = row.definition_code == OUTING_CODE
    approver_open_id = approver.open_id if approver else None
    adapter = client or FeishuOutingPilotClient(app_id=config.app_id)
    try:
        instance = adapter.lookup(profile, row.request_uuid, applicant.open_id, approver_open_id)
        if instance is not None:
            return finish(instance=instance)
        if row.upstream_instance_code or row.send_attempts >= MAX_SEND_ATTEMPTS:
            return finish(failure="outing_test_awaiting_confirmation")
        if official and not settings.FEISHU_OUTING_SUBMIT_ENABLED:
            return finish(failure="outing_submission_disabled", stop="BLOCKED")
        draft = {
            **row.draft,
            **{key: datetime.fromisoformat(row.draft[key]) for key in ("start_at", "end_at")},
        }
        nodes = None
        if official:
            try:
                option, nodes, selections, routing = official_outing_route(
                    adapter, context, draft, draft["approver_numbers"]
                )
            except (HttpError, PermissionDenied):
                return finish(failure="outing_route_changed", stop="BLOCKED")
            if routing != draft["routing"] or len(nodes) != len(selections):
                return finish(failure="outing_route_changed", stop="BLOCKED")
        else:
            option = adapter.verify_definition(profile, applicant.open_id, approver_open_id)
        with transaction.atomic():
            row = FeishuOutingTestRequest.objects.select_for_update().get(pk=row_id)
            if row.lease_until != lease:
                return
            if _eligible(row) is None or official and not settings.FEISHU_OUTING_SUBMIT_ENABLED:
                return finish(failure="outing_test_authority_changed", stop="BLOCKED")
            row.send_attempts += 1
            row.save(update_fields=["send_attempts"])
        try:
            code = adapter.create(
                profile,
                row.request_uuid,
                applicant.open_id,
                approver_open_id,
                draft,
                option,
                **({"nodes": nodes} if official else {}),
            )
        except ApprovalReadError as error:
            if error.upstream_code in {1390001, 1390013, 1390015}:
                return finish(failure="outing_test_creation_rejected", stop="FAILED")
            raise
        return finish(accepted_code=code)
    except ApprovalReadError as error:
        stop = error.code in {DEFINITION_REQUIRED, "outing_test_instance_mismatch"}
        if stop:
            return finish(failure=error.code, stop="BLOCKED")
        return finish(failure="outing_test_awaiting_confirmation")
