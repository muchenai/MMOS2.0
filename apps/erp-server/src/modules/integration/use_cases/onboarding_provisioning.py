"""Feishu HR directory lookups and confirmed, idempotent creates for an onboarding case."""

import re
from datetime import timedelta
from email.utils import parsedate_to_datetime

import httpx
from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from modules.organization.models import FeishuDepartmentMapping

from ..feishu.contact_client import FeishuContactClient
from ..feishu.oauth_client import CONTACT_URL, TENANT_TOKEN_URL, FeishuError, identifier
from ..models import FeishuSyncConfig
from .candidate_sync_config import current_candidate_sync_config
from .onboarding_activation import onboarding_directory_app


def provisioning_directory(source):
    try:
        config = current_candidate_sync_config()
    except ValueError:
        raise FeishuError("directory_config") from None
    if config.source != source:
        raise FeishuError("directory_config")
    tenant = config.table["tenant_key"]
    return onboarding_directory_app(tenant).app_id, tenant


def _app(app_id, tenant_key):
    app = onboarding_directory_app(tenant_key)
    if app.app_id != app_id:
        raise FeishuError("directory_config")
    return app


def _write_config(app_id, tenant_key):
    config = FeishuSyncConfig.objects.filter(
        app_id=app_id, tenant__tenant_key=tenant_key, read_enabled=True, writeback_enabled=True
    ).first()
    if config is None:
        raise FeishuError("directory_write_disabled")
    return config


def provisioning_department(app_id, tenant_key, department_id):
    _app(app_id, tenant_key)
    company = _write_config(app_id, tenant_key).company_id
    external = (
        FeishuDepartmentMapping.objects.filter(
            app_id=app_id,
            tenant_key=tenant_key,
            organization_id=department_id,
            organization__company_id=company,
            organization__status="ACTIVE",
            organization__deleted_at__isnull=True,
            organization__organization_type="DEPARTMENT",
        )
        .values_list("external_id", flat=True)
        .first()
    )
    if not external or not re.fullmatch(r"od-[A-Za-z0-9_-]{1,120}", external):
        raise FeishuError("department_unmapped")
    return external


def find_onboarding_company_account(*, app_id, tenant_key, employee_no, expected_user_id=None):
    adapter = FeishuContactClient(app=_app(app_id, tenant_key))
    if expected_user_id:
        # After a possibly sent request only read its original, tenant-unique user_id.
        record = adapter.fetch_contact(expected_user_id, user_id_type="user_id")
        if record["employee_no"] != employee_no or not record["open_id"]:
            raise FeishuError("identity_conflict")
        return record["open_id"]
    # The adapter exhausts authorized pages and rejects truncated or inconsistent reads.
    visible = adapter.list_directory_users()
    if visible and not any(r["employee_no"] for r in visible):
        raise FeishuError("directory_read")
    matches = [r for r in visible if r["employee_no"] == employee_no]
    if len(matches) > 1:
        raise FeishuError("identity_conflict")
    if matches:
        return matches[0]["open_id"]
    return None


def _receipt_time(response, started):
    # Only the first, successful CREATE response can supply this evidence. GET join_time
    # is an employment date; an idempotent replay or later observation cannot start a timer.
    try:
        value = parsedate_to_datetime(response.headers["Date"])
    except (KeyError, ValueError, TypeError, OverflowError):
        return None
    if timezone.is_naive(value) or not started - timedelta(seconds=1) <= value <= timezone.now():
        return None
    return value


def feishu_employee_type(value=None) -> int:
    """Map MMOS/Feishu candidate personnel types to Feishu contact API employee_type (1..5)."""
    if isinstance(value, int) and not isinstance(value, bool) and value in (1, 2, 3, 4, 5):
        return value
    text = str(value or "").strip()
    upper = text.upper()
    if "全职" in text or upper in {"FULL_TIME", "FULLTIME"}:
        return 1
    if "实习" in text or upper in {"INTERN", "INTERNSHIP", "STUDENT_INTERN", "FORMER_INTERN"}:
        return 2
    if "外包" in text or upper in {"OUTSOURCING", "OUTSOURCE"}:
        return 3
    if (
        "劳务" in text
        or "兼职" in text
        or "返聘" in text
        or upper in {"LABOR", "PART_TIME", "CONTRACTOR", "REEMPLOYED", "REHIRED", "LABOR_REHIRED"}
    ):
        return 4
    if "顾问" in text or upper in {"CONSULTANT", "ADVISOR"}:
        return 5
    return 1


@sensitive_variables()
def create_onboarding_company_account(
    *,
    app_id,
    tenant_key,
    employee_no,
    reference,
    name,
    phone,
    department_id,
    employee_type=None,
    transport=None,
):
    if not settings.FEISHU_ONBOARDING_ACCOUNT_CREATION_ENABLED:
        raise FeishuError("creation_disabled")
    app = _app(app_id, tenant_key)
    _write_config(app_id, tenant_key)
    adapter = FeishuContactClient(app=app)
    user_id = "mmos" + reference.hex
    with httpx.Client(timeout=10, follow_redirects=False, transport=transport) as client:
        try:
            token = adapter._json(
                client,
                "POST",
                TENANT_TOKEN_URL,
                json={
                    "app_id": app.app_id,
                    "app_secret": app.app_secret,
                },
            )
            headers = {"Authorization": "Bearer " + identifier(token, "tenant_access_token", 4096)}
        except FeishuError:
            raise FeishuError("create_auth_failed") from None
        started = timezone.now()
        try:
            response = client.post(
                CONTACT_URL.rstrip("/"),
                headers=headers,
                params={
                    "user_id_type": "user_id",
                    "department_id_type": "open_department_id",
                    "client_token": str(reference),
                },
                json={
                    "user_id": user_id,
                    "employee_no": employee_no,
                    "name": name,
                    "mobile": phone,
                    "department_ids": [department_id],
                    "employee_type": feishu_employee_type(employee_type),
                },
            )
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise FeishuError("create_unknown") from None
    if not isinstance(body, dict):
        raise FeishuError("create_unknown")
    if response.status_code in (400, 403) and body.get("code") in (40001, 40004, 99991672):
        raise FeishuError("create_rejected")
    if body.get("code") in (41001, 41011, 44051):
        raise FeishuError("create_conflict")
    if not response.is_success or body.get("code") != 0:
        raise FeishuError("create_unknown")
    data = body.get("data")
    user = data.get("user") if isinstance(data, dict) else None
    if (
        not isinstance(user, dict)
        or user.get("user_id") != user_id
        or user.get("employee_no") != employee_no
    ):
        raise FeishuError("create_unknown")
    open_id = user.get("open_id")
    if not isinstance(open_id, str) or not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,125}", open_id):
        raise FeishuError("create_unknown")
    return open_id, _receipt_time(response, started)
