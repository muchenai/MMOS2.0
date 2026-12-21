"""SDK 原始观察记录不可变；独立任务在官方 API 核验后才可执行业务。"""

import logging
import time
from datetime import UTC, datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..feishu.approval_field_mapping import MAPPINGS
from ..feishu.apps import approval_app
from ..feishu.attendance_forms import attendance_codes
from ..feishu.event_verifier import (
    VerificationError,
    approval_observation_codes,
    parse_approval_notification,
)
from ..feishu.outing import OUTING_CODES
from ..feishu.outing_pilot import pilot_profile
from ..feishu.payroll_approval import payroll_notification_codes
from ..models import FeishuSyncConfig, IntegrationInboxEvent
from .approval_inbox import PROVIDER, scoped_digest

logger = logging.getLogger(__name__)


def _dispatch_execution_observation(event_id):
    from ..tasks import queue_approval_execution_observation_task as task

    try:
        # SDK acknowledgement has a three-second budget. Broker failure is recovered
        # by the bounded instance scanner, never by doing remote work in this handler.
        with task.app.connection_for_write(connect_timeout=0.5) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            task.apply_async(args=[event_id], connection=broker, retry=False)
    except Exception:
        logger.warning("hr_approval_observation_queue_unavailable")


def _dispatch_display_enrichment(event_id):
    from ..tasks import enrich_approval_display_task as task

    try:
        with task.app.connection_for_write(connect_timeout=0.5) as broker:
            broker.transport_options = {
                **broker.transport_options,
                "socket_connect_timeout": 0.5,
                "socket_timeout": 0.5,
                "retry_on_timeout": False,
            }
            task.apply_async(args=[event_id], connection=broker, retry=False)
    except Exception:
        logger.warning("hr_approval_display_queue_unavailable")


def _config(*, lock=False):
    if (
        not settings.FEISHU_APPROVAL_WEBSOCKET_ENABLED
        or not approval_app().app_id
        or not approval_app().app_secret
        or len(settings.FEISHU_ALLOWED_TENANT_KEYS) != 1
    ):
        raise VerificationError("approval_observation_not_configured")
    query = FeishuSyncConfig.objects.select_related("tenant", "company")
    if lock:
        query = query.select_for_update(of=("self", "tenant", "company"))
    row = query.filter(
        app_id=approval_app().app_id,
        tenant__tenant_key=settings.FEISHU_ALLOWED_TENANT_KEYS[0],
    ).first()
    if not row or not row.read_enabled or row.tenant.status != "ACTIVE":
        raise VerificationError("approval_observation_not_configured")
    try:
        row.full_clean()
    except ValidationError:
        raise VerificationError("approval_observation_not_configured") from None
    return row


def check_approval_observation_config():
    """无联网、无写入的预检；接收事务内再次核验配置。"""
    return _config()


@sensitive_variables()
def observe_approval_event(body: bytes):
    """仅供 SDK 适配器调用；没有对外 HTTP/字典入口，不构造业务执行证据。"""
    event = parse_approval_notification(
        body,
        app_id=approval_app().app_id,
        allowed_tenants=settings.FEISHU_ALLOWED_TENANT_KEYS,
        now=time.time(),
        approval_codes=approval_observation_codes(),
    )
    with transaction.atomic():
        # 在 SDK 三秒响应预算内快速失败；不能让数据库锁占满接收线程。
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '1500ms'")
            cursor.execute("SET LOCAL lock_timeout = '1000ms'")
        config = _config(lock=True)
        row, created = record_approval_observation(event, config)
        if event.approval_code in payroll_notification_codes("hr", event.app_id, event.tenant_key):
            if created:
                schedule_salary_verification(row)
            return row
        profile = pilot_profile()
        att_codes = set(attendance_codes())
        executable_codes = {mapping.approval_code for mapping in MAPPINGS.values()}
        if created and event.approval_code in att_codes:
            from ..services import request_attendance_event_read

            request_attendance_event_read(row.pk)
        elif created:
            transaction.on_commit(lambda: _dispatch_display_enrichment(row.pk), robust=True)
        if created and (
            event.approval_code in OUTING_CODES or profile and event.approval_code == profile.code
        ):
            from .outing_pilot import record_outing_test_event

            transaction.on_commit(lambda: record_outing_test_event(row), robust=True)
        if (
            created
            and event.approval_code in executable_codes
            and event.approval_code not in OUTING_CODES
            and event.approval_code not in att_codes
            and (profile is None or event.approval_code != profile.code)
            and settings.FEISHU_APPROVAL_EXECUTION_ENABLED
        ):
            transaction.on_commit(lambda: _dispatch_execution_observation(row.pk), robust=True)
        return row


def record_approval_observation(event, config):
    event_key = scoped_digest(event.app_id, event.tenant_key, event.event_id)
    row, created = IntegrationInboxEvent.objects.get_or_create(
        event_id=f"feishu-approval:{event_key}",
        defaults=dict(
            config=config,
            config_version=config.version,
            app_id=event.app_id,
            tenant=config.tenant,
            external_event_id=event.event_id,
            instance_code=event.instance_code,
            approval_code=event.approval_code,
            approval_status=event.status,
            event_key=event_key,
            provider=PROVIDER,
            transport="SDK_WEBSOCKET",
            event_type="approval_instance",
            correlation_key=scoped_digest(event.app_id, event.tenant_key, event.instance_code),
            event_version=event.operation_time,
            payload_hash=event.payload_hash,
            verified_at=timezone.now(),
            occurred_at=datetime.fromtimestamp(event.operation_time / 1000, UTC),
            status="OBSERVED",
        ),
    )
    if not created and (row.provider != PROVIDER or row.payload_hash != event.payload_hash):
        raise VerificationError("approval_observation_conflict")
    return row, created


def schedule_salary_verification(row):
    if row.approval_status != "APPROVED":
        return

    def dispatch():
        from ..tasks import verify_salary_approval_task as task

        try:
            with task.app.connection_for_write(connect_timeout=0.5) as broker:
                broker.transport_options = {
                    **broker.transport_options,
                    "socket_connect_timeout": 0.5,
                    "socket_timeout": 0.5,
                    "retry_on_timeout": False,
                }
                task.apply_async(args=[row.pk], connection=broker, retry=False)
        except Exception:
            logger.warning("salary_approval_queue_unavailable receipt=%s", row.pk)

    transaction.on_commit(dispatch, robust=True)


def verify_salary_approval(event_id):
    """SDK 事件仅提示回查。必须另行核验飞书当前终审详情及对应版本。"""
    from modules.payroll import services as payroll

    row = (
        IntegrationInboxEvent.objects.select_related("tenant", "config")
        .filter(
            pk=event_id,
            provider=PROVIDER,
            transport="SDK_WEBSOCKET",
            status="OBSERVED",
            approval_status="APPROVED",
            verified_at__isnull=False,
            tenant__status="ACTIVE",
            config__read_enabled=True,
            config__approval_enabled=True,
            config__company__status="ACTIVE",
        )
        .first()
    )
    if (
        not row
        or row.config.version != row.config_version
        or row.config.app_id != row.app_id
        or row.config.tenant_id != row.tenant_id
    ):
        return False
    if not any(
        row.approval_code in payroll_notification_codes(domain, row.app_id, row.tenant.tenant_key)
        for domain in ("hr", "finance")
    ):
        return False
    return payroll.sync_salary_approval(row.instance_code, event_id=row.pk)
