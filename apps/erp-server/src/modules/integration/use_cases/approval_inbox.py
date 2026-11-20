"""审批唯一可信接收边界：原始字节自行验签后持久化，绝不接受自报 verified。"""

import hashlib
import json
import time
from datetime import UTC, datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..feishu.apps import approval_app
from ..feishu.event_verifier import VerificationChallenge, verify_approval_request
from ..models import FeishuSyncConfig, IntegrationInboxEvent

PROVIDER = "FEISHU_APPROVAL_V1"


def scoped_digest(*values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


@sensitive_variables()
def receive_approval_request(body: bytes, headers):
    """内部接收服务；HTTP 入口仍由部署门槛隔离。签名失败在任何 DB 写入前返回。"""
    event = verify_approval_request(
        body,
        headers,
        encrypt_key=settings.FEISHU_HR_EVENT_ENCRYPT_KEY
        if settings.FEISHU_APPROVAL_APP_PROFILE == "hr"
        else settings.FEISHU_EVENT_ENCRYPT_KEY,
        verification_token=settings.FEISHU_HR_EVENT_VERIFICATION_TOKEN
        if settings.FEISHU_APPROVAL_APP_PROFILE == "hr"
        else settings.FEISHU_EVENT_VERIFICATION_TOKEN,
        app_id=approval_app().app_id,
        allowed_tenants=settings.FEISHU_ALLOWED_TENANT_KEYS,
        now=time.time(),
    )
    if isinstance(event, VerificationChallenge):
        return event
    with transaction.atomic():
        config = (
            FeishuSyncConfig.objects.select_for_update(of=("self",))
            .select_related("tenant", "company")
            .filter(app_id=event.app_id, tenant__tenant_key=event.tenant_key)
            .first()
        )
        if (
            config is None
            or not config.approval_enabled
            or config.authority_mode != "ERP"
            or config.tenant.status != "ACTIVE"
        ):
            raise HttpError(503, "审批接收配置尚未启用")
        try:
            config.full_clean()
        except ValidationError:
            raise HttpError(503, "审批配置需要核查") from None
        event_key = scoped_digest(event.app_id, event.tenant_key, event.event_id)
        event_id = f"feishu-approval:{event_key}"
        row = IntegrationInboxEvent.objects.filter(event_id=event_id).first()
        if row:
            if row.provider != PROVIDER or row.payload_hash != event.payload_hash:
                raise HttpError(409, "审批事件标识与已接收内容冲突")
            return row
        try:
            with transaction.atomic():
                row = IntegrationInboxEvent.objects.create(
                    config=config,
                    config_version=config.version,
                    app_id=event.app_id,
                    tenant=config.tenant,
                    external_event_id=event.event_id,
                    instance_code=event.instance_code,
                    approval_code=event.approval_code,
                    approval_status=event.status,
                    event_id=event_id,
                    event_key=event_key,
                    provider=PROVIDER,
                    transport="HTTP_SIGNED",
                    event_type="approval_instance",
                    correlation_key=scoped_digest(
                        event.app_id, event.tenant_key, event.instance_code
                    ),
                    event_version=event.operation_time,
                    payload_hash=event.payload_hash,
                    verified_at=timezone.now(),
                    occurred_at=datetime.fromtimestamp(event.operation_time / 1000, UTC),
                    status="RECEIVED",
                )
        except IntegrityError:
            # Another verified request may have inserted the same event after the
            # initial lookup. Treat an identical payload as an idempotent success.
            row = IntegrationInboxEvent.objects.filter(event_id=event_id).first()
            if row is None:
                raise
            if row.provider != PROVIDER or row.payload_hash != event.payload_hash:
                raise HttpError(409, "审批事件标识与已接收内容冲突") from None
            return row
        from .approval_recovery import enqueue_approval_event

        transaction.on_commit(lambda: enqueue_approval_event(row.pk))
        return row
